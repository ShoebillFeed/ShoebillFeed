from unittest.mock import MagicMock, patch

import httpx

from app.services.llm.ollama_provider import (
    _NUM_CTX_BUCKET,
    _NUM_CTX_FLOOR,
    OllamaProvider,
    _num_ctx_for,
    _qualified_model,
    _timeout_for,
)


class TestNumCtxFor:
    def test_floor_for_short_prompts(self):
        assert _num_ctx_for("short system", "short user", 512) == 4096

    def test_scales_with_prompt_size(self):
        long_system = "word " * 5000  # ~25000 chars
        assert _num_ctx_for(long_system, "user", 4096) > 4096

    def test_uses_a_conservative_char_to_token_ratio(self):
        # Deliberately above the floor, so the ratio is what decides the
        # result rather than being swallowed by max(_NUM_CTX_FLOOR, ...).
        text = "x" * 30000
        raw = 30000 // 3 + 512
        assert _num_ctx_for(text, "", 0) >= raw
        # ...and the estimate isn't wildly over-generous: rounding up to the
        # bucket is the only slack between the two.
        assert _num_ctx_for(text, "", 0) - raw < _NUM_CTX_BUCKET

    def test_scales_with_requested_output_tokens(self):
        assert _num_ctx_for("s", "u", 20000) > _num_ctx_for("s", "u", 512)


class TestNumCtxBucketing:
    """Ollama keeps one loaded model per context size, so a fresh num_ctx on
    every request evicted and reloaded the model each time. The sizes have to
    collapse onto a reusable set, without ever dropping below what the
    estimate asked for."""

    def test_every_result_is_a_multiple_of_the_bucket(self):
        for chars in range(0, 40000, 311):  # a prime-ish step, to hit odd sizes
            assert _num_ctx_for("x" * chars, "", 777) % _NUM_CTX_BUCKET == 0

    def test_the_floor_is_itself_a_whole_number_of_buckets(self):
        # Otherwise the floor would be the one value that isn't reusable.
        assert _NUM_CTX_FLOOR % _NUM_CTX_BUCKET == 0

    def test_rounding_never_goes_below_what_was_asked_for(self):
        for chars in range(0, 40000, 311):
            needed = chars // 3 + 1024 + 512
            assert _num_ctx_for("x" * chars, "", 1024) >= needed

    def test_nearby_prompt_sizes_collapse_onto_one_value(self):
        # The actual bug: consecutive articles differing by a few words each
        # produced a unique num_ctx (4773, 4782, 4785...) and a reload apiece.
        base = "word " * 4000
        sizes = {_num_ctx_for(base + "x" * n, "", 1024) for n in range(0, 300, 7)}
        assert len(sizes) == 1

    def test_a_genuinely_larger_prompt_still_gets_a_larger_window(self):
        # Bucketing must not flatten everything onto the floor.
        small = _num_ctx_for("word " * 1000, "", 1024)
        large = _num_ctx_for("word " * 20000, "", 1024)
        assert large > small

    def test_a_whole_feed_of_prompts_uses_only_a_handful_of_sizes(self):
        # The point of the change: not "one size", but few enough that the
        # loaded model is usually the one already needed.
        sizes = {_num_ctx_for("word " * (500 + n), "", 1024) for n in range(0, 2000)}
        assert len(sizes) <= 3

    def test_an_exact_bucket_multiple_is_not_rounded_up_further(self):
        # A value already on a boundary shouldn't jump a whole bucket; that
        # would waste a full block of context on the common case.
        system = "x" * (3 * (_NUM_CTX_BUCKET * 4 - 512 - 1024))
        assert _num_ctx_for(system, "", 1024) == _NUM_CTX_BUCKET * 4


class TestOllamaProviderIncludesNumCtx:
    """Regression coverage for the bug where num_predict was set but num_ctx
    wasn't -- a prompt + requested output larger than the model's default
    context window silently produced a truncated or empty response instead
    of erroring (surfaced by the podcast script prompt at longer episode
    lengths). Every payload-building method must set num_ctx explicitly."""

    def _provider(self):
        return OllamaProvider(base_url="http://ollama.test", model="qwen2.5:3b")

    def test_complete(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": "{}"}) as mock_post:
            provider._complete(system="sys", user="usr", max_tokens=2048)
        payload = mock_post.call_args.args[0]
        assert payload["options"]["num_ctx"] >= 4096

    def test_process_item(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": '{"keywords": [], "abstract": "x"}'}) as mock_post:
            provider.process_item("Title", "Content", categories=[])
        payload = mock_post.call_args.args[0]
        assert "num_ctx" in payload["options"]

    def test_process_cluster(self):
        provider = self._provider()
        response = '{"unified_abstract": "x", "keywords": [], "source_summaries": {}}'
        with patch.object(provider, "_post", return_value={"response": response}) as mock_post:
            provider.process_cluster(items=[{"title": "T", "content": "C", "source_name": "S"}], categories=[])
        payload = mock_post.call_args.args[0]
        assert "num_ctx" in payload["options"]

    def test_extract_newsletter_items(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": '{"items": []}'}) as mock_post:
            provider.extract_newsletter_items(content="hello", categories=[])
        payload = mock_post.call_args.args[0]
        assert "num_ctx" in payload["options"]

    def test_larger_prompt_gets_a_larger_num_ctx_than_a_small_one(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": '{"items": []}'}) as mock_post:
            provider.extract_newsletter_items(content="hi", categories=[])
        small_ctx = mock_post.call_args.args[0]["options"]["num_ctx"]

        with patch.object(provider, "_post", return_value={"response": '{"items": []}'}) as mock_post:
            provider.extract_newsletter_items(content="word " * 3000, categories=[])
        large_ctx = mock_post.call_args.args[0]["options"]["num_ctx"]

        assert large_ctx > small_ctx


class TestOllamaProviderThinkFallback:
    """Regression coverage: once a `think: true` request 400s (some models,
    e.g. gemma3, don't support the think/no-think toggle at all -- confirmed
    against a real deployment's logs), every subsequent call must skip
    sending `think` altogether instead of paying a wasted extra round-trip
    on *every single future request* too, not just the first."""

    def _provider(self):
        return OllamaProvider(base_url="http://ollama.test", model="gemma3:12b")

    def _response(self, status_code, body=None):
        return httpx.Response(
            status_code,
            json=body if body is not None else {"response": "{}"},
            request=httpx.Request("POST", "http://ollama.test/api/generate"),
        )

    def test_falls_back_and_retries_once_on_a_think_unsupported_400(self):
        provider = self._provider()
        with patch.object(provider.client, "post", side_effect=[self._response(400), self._response(200)]) as mock_post:
            result = provider._post({"model": "gemma3:12b", "think": True})
        assert result == {"response": "{}"}
        assert mock_post.call_count == 2
        assert mock_post.call_args_list[1].kwargs["json"]["think"] is False

    def test_caches_think_unsupported_so_later_calls_skip_the_wasted_request(self):
        provider = self._provider()
        with patch.object(provider.client, "post", side_effect=[self._response(400), self._response(200)]):
            provider._post({"model": "gemma3:12b", "think": True})
        assert provider._think_unsupported is True

        with patch.object(provider.client, "post", return_value=self._response(200)) as mock_post:
            provider._post({"model": "gemma3:12b", "think": True})
        # Only one request this time -- no wasted 400 round-trip.
        assert mock_post.call_count == 1
        assert mock_post.call_args.kwargs["json"]["think"] is False

    def test_does_not_touch_think_when_the_model_supports_it(self):
        provider = self._provider()
        with patch.object(provider.client, "post", return_value=self._response(200)) as mock_post:
            provider._post({"model": "qwen3:8b", "think": True})
        assert mock_post.call_count == 1
        assert mock_post.call_args.kwargs["json"]["think"] is True
        assert provider._think_unsupported is False

    def test_a_400_unrelated_to_think_is_not_retried(self):
        provider = self._provider()
        with patch.object(provider.client, "post", return_value=self._response(400)) as mock_post:
            try:
                provider._post({"model": "gemma3:12b"})  # no "think" key at all
                raised = False
            except httpx.HTTPStatusError:
                raised = True
        assert raised
        assert mock_post.call_count == 1


class TestTimeoutFor:
    def test_floor_for_small_outputs(self):
        assert _timeout_for(max_tokens=256, floor=300.0) == 300.0

    def test_scales_above_the_floor_for_large_outputs(self):
        # A max-length podcast episode's script call (8192 tokens) at the
        # conservative slow-CPU estimate should run well past a 300s floor.
        assert _timeout_for(max_tokens=8192, floor=300.0) > 300.0

    def test_respects_a_higher_configured_floor(self):
        assert _timeout_for(max_tokens=100, floor=900.0) == 900.0


class TestOllamaProviderIncludesTimeout:
    """Regression coverage for the bug this fixes: a large generation (e.g.
    the podcast script, once num_ctx started letting it actually run to
    completion instead of returning a fast truncated response) could exceed
    the client's fixed request timeout and fail as a timeout error instead
    of succeeding slowly. The per-request timeout must scale with the
    requested output size, not stay fixed at the configured floor."""

    def _provider(self, timeout=300):
        return OllamaProvider(base_url="http://ollama.test", model="qwen2.5:3b", timeout=timeout)

    def test_complete_uses_a_timeout_scaled_to_max_tokens(self):
        provider = self._provider(timeout=300)
        with patch.object(provider, "_post", return_value={"response": "{}"}) as mock_post:
            provider._complete(system="sys", user="usr", max_tokens=8192)
        assert mock_post.call_args.kwargs["timeout"] > 300

    def test_complete_falls_back_to_the_configured_floor_for_small_calls(self):
        provider = self._provider(timeout=300)
        with patch.object(provider, "_post", return_value={"response": "{}"}) as mock_post:
            provider._complete(system="sys", user="usr", max_tokens=256)
        assert mock_post.call_args.kwargs["timeout"] == 300

    def test_process_item_passes_a_timeout(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": '{"keywords": [], "abstract": "x"}'}) as mock_post:
            provider.process_item("Title", "Content", categories=[])
        assert mock_post.call_args.kwargs["timeout"] is not None

    def test_process_cluster_passes_a_timeout(self):
        provider = self._provider()
        response = '{"unified_abstract": "x", "keywords": [], "source_summaries": {}}'
        with patch.object(provider, "_post", return_value={"response": response}) as mock_post:
            provider.process_cluster(items=[{"title": "T", "content": "C", "source_name": "S"}], categories=[])
        assert mock_post.call_args.kwargs["timeout"] is not None

    def test_extract_newsletter_items_passes_a_timeout(self):
        provider = self._provider()
        with patch.object(provider, "_post", return_value={"response": '{"items": []}'}) as mock_post:
            provider.extract_newsletter_items(content="hello", categories=[])
        assert mock_post.call_args.kwargs["timeout"] is not None


class TestOllamaHealthCheck:
    """A reachable daemon is not the same as a usable one: the configured
    model has to actually be pulled, or every real call 404s while the
    health row stays green."""

    def _provider(self, model="qwen3:8b"):
        return OllamaProvider(base_url="http://ollama.test", model=model)

    def _resp(self, names, status=200):
        resp = httpx.Response(status, json={"models": [{"name": n} for n in names]})
        return resp

    def test_healthy_when_the_configured_model_is_installed(self):
        provider = self._provider()
        with patch.object(provider.client, "get", return_value=self._resp(["llama3:8b", "qwen3:8b"])):
            assert provider.health_check() is True

    def test_unhealthy_when_the_configured_model_is_not_installed(self):
        provider = self._provider()
        with patch.object(provider.client, "get", return_value=self._resp(["llama3:8b"])):
            assert provider.health_check() is False

    def test_unhealthy_when_nothing_is_installed_at_all(self):
        provider = self._provider()
        with patch.object(provider.client, "get", return_value=httpx.Response(200, json={})):
            assert provider.health_check() is False

    def test_a_bare_model_name_matches_the_latest_tag(self):
        # Ollama resolves "qwen3" to "qwen3:latest"; /api/tags only ever
        # reports the qualified form.
        provider = self._provider(model="qwen3")
        with patch.object(provider.client, "get", return_value=self._resp(["qwen3:latest"])):
            assert provider.health_check() is True

    def test_an_explicit_tag_must_match_exactly(self):
        provider = self._provider(model="qwen3:8b")
        with patch.object(provider.client, "get", return_value=self._resp(["qwen3:4b"])):
            assert provider.health_check() is False

    def test_unhealthy_on_non_200(self):
        provider = self._provider()
        with patch.object(provider.client, "get", return_value=httpx.Response(503)):
            assert provider.health_check() is False

    def test_unhealthy_when_the_request_raises(self):
        provider = self._provider()
        with patch.object(provider.client, "get", side_effect=httpx.ConnectError("refused")):
            assert provider.health_check() is False


class TestQualifiedModel:
    def test_appends_latest_to_a_bare_name(self):
        assert _qualified_model("qwen3") == "qwen3:latest"

    def test_leaves_an_explicit_tag_alone(self):
        assert _qualified_model("qwen3:8b") == "qwen3:8b"


class TestOllamaThinkingFieldFallback:
    """Some thinking models answer into `thinking` and leave `response`
    empty (qwen3:4b on Ollama 0.30.10, confirmed against a real deployment).
    It comes back 200 with done_reason "stop", so the 400-based
    _think_unsupported fallback can't catch it -- every item would parse an
    empty string instead. qwen3:8b answers normally, so this is per-model,
    not per-family."""

    def _provider(self):
        return OllamaProvider(base_url="http://ollama.test", model="qwen3:4b")

    def _post(self, provider, payload_json):
        fake = MagicMock(status_code=200)
        fake.json.return_value = payload_json
        fake.raise_for_status.return_value = None
        with patch.object(provider.client, "post", return_value=fake):
            return provider._post({"model": "qwen3:4b", "prompt": "x"})

    def test_uses_thinking_when_response_is_empty(self):
        out = self._post(self._provider(), {"response": "", "thinking": '{"ok": true}'})
        assert out["response"] == '{"ok": true}'

    def test_uses_thinking_when_response_is_only_whitespace(self):
        out = self._post(self._provider(), {"response": "   \n", "thinking": '{"ok": true}'})
        assert out["response"] == '{"ok": true}'

    def test_prefers_a_real_response_over_thinking(self):
        # The normal case for every other model: never let reasoning text
        # override an actual answer.
        out = self._post(self._provider(), {"response": '{"real": 1}', "thinking": "musing"})
        assert out["response"] == '{"real": 1}'

    def test_leaves_an_empty_response_alone_when_there_is_no_thinking(self):
        out = self._post(self._provider(), {"response": "", "thinking": ""})
        assert out["response"] == ""

    def test_tolerates_a_payload_with_neither_key(self):
        assert self._post(self._provider(), {"done_reason": "stop"}) == {"done_reason": "stop"}
