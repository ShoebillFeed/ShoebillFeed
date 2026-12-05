from unittest.mock import MagicMock, patch

import pytest

from app.services import embedding
from app.services.embedding import EMBEDDING_DIM, generate_embedding


@pytest.fixture(autouse=True)
def ollama_configured(monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "ollama_base_url", "http://ollama.test")
    monkeypatch.setattr(settings, "ollama_embedding_model", "nomic-embed-text")


def _resp(status=200, payload=None):
    r = MagicMock(status_code=status)
    r.json.return_value = payload or {}
    r.raise_for_status.return_value = None
    return r


class TestKeepAlive:
    """Without keep_alive, embeddings fall back to Ollama's 5-minute default
    and the embedding model unloads between processing batches, paying a full
    reload on the next one. The generate path already pins 30m."""

    def test_sent_on_the_modern_embed_endpoint(self):
        ok = _resp(payload={"embeddings": [[0.1] * EMBEDDING_DIM]})
        with patch.object(embedding.httpx, "post", return_value=ok) as post:
            generate_embedding("hello")
        assert post.call_args.kwargs["json"]["keep_alive"] == embedding._KEEP_ALIVE

    def test_sent_on_the_legacy_embeddings_fallback(self):
        legacy = _resp(payload={"embedding": [0.1] * EMBEDDING_DIM})
        with patch.object(embedding.httpx, "post", side_effect=[_resp(status=404), legacy]) as post:
            generate_embedding("hello")
        # Second call is the /api/embeddings retry.
        assert post.call_args.args[0].endswith("/api/embeddings")
        assert post.call_args.kwargs["json"]["keep_alive"] == embedding._KEEP_ALIVE


class TestGenerateEmbedding:
    def test_returns_the_vector_from_the_modern_endpoint(self):
        ok = _resp(payload={"embeddings": [[0.5] * EMBEDDING_DIM]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            assert generate_embedding("hello") == [0.5] * EMBEDDING_DIM

    def test_returns_none_on_a_dimension_mismatch(self):
        # A wrong OLLAMA_EMBEDDING_MODEL must not write a bad-width vector
        # into a column declared vector(768).
        ok = _resp(payload={"embeddings": [[0.5] * 512]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            assert generate_embedding("hello") is None

    def test_returns_none_when_ollama_is_unreachable(self):
        # Callers treat None as "fall back to keyword clustering".
        with patch.object(embedding.httpx, "post", side_effect=Exception("refused")):
            assert generate_embedding("hello") is None

    def test_returns_none_without_a_configured_base_url(self, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "ollama_base_url", "")
        with patch.object(embedding.httpx, "post") as post:
            assert generate_embedding("hello") is None
        post.assert_not_called()


class TestProbeEmbeddingHealth:
    """Surfaces the one clustering failure that had no visible symptom: a
    wrong OLLAMA_EMBEDDING_MODEL that is pulled and answering normally, so
    every call succeeds, returns the wrong vector width, and gets discarded
    by generate_embedding() -- leaving clustering silently keyword-only."""

    def test_healthy_when_the_dimensions_match(self):
        ok = _resp(payload={"embeddings": [[0.1] * EMBEDDING_DIM]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            health = embedding.probe_embedding_health()
        assert health.configured is True
        assert health.healthy is True
        assert health.dimensions == EMBEDDING_DIM
        assert health.dimension_mismatch is False
        assert health.error is None

    def test_reports_a_dimension_mismatch_as_its_own_outcome(self):
        ok = _resp(payload={"embeddings": [[0.1] * 1024]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            health = embedding.probe_embedding_health()
        assert health.healthy is False
        assert health.dimension_mismatch is True
        assert health.dimensions == 1024
        # Both numbers must be in the message: the whole point is that the
        # user can tell which model to switch back to.
        assert "1024" in health.error
        assert str(EMBEDDING_DIM) in health.error

    def test_a_mismatch_still_reports_the_model_name(self, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "ollama_embedding_model", "mxbai-embed-large")
        ok = _resp(payload={"embeddings": [[0.1] * 1024]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            health = embedding.probe_embedding_health()
        assert health.model == "mxbai-embed-large"
        assert "mxbai-embed-large" in health.error

    def test_unconfigured_is_not_reported_as_a_fault(self, monkeypatch):
        # Embeddings are Ollama-only regardless of which provider does text
        # generation, so an Anthropic-only deployment has none and nothing
        # is broken. configured=False is what lets the UI say that.
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "ollama_base_url", "")
        with patch.object(embedding.httpx, "post") as post:
            health = embedding.probe_embedding_health()
        post.assert_not_called()
        assert health.configured is False
        assert health.dimension_mismatch is False
        assert "keyword" in health.error.lower()

    def test_an_unpulled_model_names_the_pull_command(self):
        import httpx as real_httpx

        resp = MagicMock(status_code=404)
        err = real_httpx.HTTPStatusError("not found", request=MagicMock(), response=resp)
        # 404 on /api/embed triggers the legacy-endpoint retry, which then
        # raises -- so this is the retry failing, not the first call.
        # An exception instance in a side_effect list is raised, not returned.
        with patch.object(embedding.httpx, "post", side_effect=[_resp(status=404), err]):
            health = embedding.probe_embedding_health()
        assert health.healthy is False
        assert health.dimension_mismatch is False
        assert "ollama pull" in health.error

    def test_unreachable_is_reported_without_raising(self):
        with patch.object(embedding.httpx, "post", side_effect=ConnectionError("refused")):
            health = embedding.probe_embedding_health()
        assert health.configured is True
        assert health.healthy is False
        assert health.dimension_mismatch is False
        assert "refused" in health.error

    def test_an_empty_vector_is_a_failure_not_a_mismatch(self):
        ok = _resp(payload={"embeddings": []})
        with patch.object(embedding.httpx, "post", return_value=ok):
            health = embedding.probe_embedding_health()
        assert health.healthy is False
        # dimensions stays None: we got nothing, rather than the wrong width.
        assert health.dimensions is None
        assert health.dimension_mismatch is False

    def test_the_probe_uses_the_same_request_path_as_real_calls(self):
        # A probe with its own copy of the transport could report healthy
        # while the real path fails. Same endpoint, same keep_alive.
        ok = _resp(payload={"embeddings": [[0.1] * EMBEDDING_DIM]})
        with patch.object(embedding.httpx, "post", return_value=ok) as post:
            embedding.probe_embedding_health()
        assert post.call_args.args[0].endswith("/api/embed")
        assert post.call_args.kwargs["json"]["keep_alive"] == embedding._KEEP_ALIVE

    def test_the_probe_follows_the_legacy_endpoint_fallback(self):
        legacy = _resp(payload={"embedding": [0.1] * EMBEDDING_DIM})
        with patch.object(embedding.httpx, "post", side_effect=[_resp(status=404), legacy]) as post:
            health = embedding.probe_embedding_health()
        assert post.call_args.args[0].endswith("/api/embeddings")
        assert health.healthy is True

    def test_a_mismatch_on_the_legacy_endpoint_is_caught_too(self):
        # The duplicated dimension check was the reason to share one
        # transport helper: both endpoints must enforce the same width.
        legacy = _resp(payload={"embedding": [0.1] * 384})
        with patch.object(embedding.httpx, "post", side_effect=[_resp(status=404), legacy]):
            health = embedding.probe_embedding_health()
        assert health.dimension_mismatch is True
        assert health.dimensions == 384


class TestEmbeddingHealthEndpoint:
    def test_is_reachable_without_auth(self, client):
        # Matches /health, /llm and /podcast-health.
        ok = _resp(payload={"embeddings": [[0.1] * EMBEDDING_DIM]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            resp = client.get("/api/settings/embedding-health")
        assert resp.status_code == 200
        assert resp.json()["healthy"] is True

    def test_exposes_the_mismatch_fields(self, client):
        ok = _resp(payload={"embeddings": [[0.1] * 1024]})
        with patch.object(embedding.httpx, "post", return_value=ok):
            body = client.get("/api/settings/embedding-health").json()
        assert body["healthy"] is False
        assert body["dimension_mismatch"] is True
        assert body["dimensions"] == 1024
        assert body["expected_dimensions"] == EMBEDDING_DIM
        assert body["error"]

    def test_reports_unconfigured_without_calling_ollama(self, client, monkeypatch):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "ollama_base_url", "")
        with patch.object(embedding.httpx, "post") as post:
            body = client.get("/api/settings/embedding-health").json()
        post.assert_not_called()
        assert body["configured"] is False
        assert body["healthy"] is False
