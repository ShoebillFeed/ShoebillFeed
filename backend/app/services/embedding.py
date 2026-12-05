import logging
from dataclasses import dataclass

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 768  # nomic-embed-text; changing the model requires a schema migration

# Matches OllamaProvider.KEEP_ALIVE. Not imported from there on purpose --
# that module pulls in the whole LLM base for what is one string -- but the
# two must not drift. Without this, embeddings fall back to Ollama's own
# default (5 min), so the embedding model unloads between processing batches
# and pays a full reload on the next one; on a shared GPU that also means it
# keeps being re-admitted alongside the generate model instead of just
# staying resident.
_KEEP_ALIVE = "30m"

# Short on purpose: the health probe pays for a real embedding call, and the
# vector's length -- the only thing it is checking -- does not depend on how
# much text went in.
_PROBE_TEXT = "shoebill embedding dimension probe"


def _request_embedding(text: str) -> list[float]:
    """One Ollama embedding call, returning the raw vector at whatever
    dimension the configured model produces. Raises on transport failure.

    Shared by generate_embedding() and probe_embedding_health() so the health
    check exercises the same request path, endpoint fallback included, that
    real embedding calls take -- a probe with its own copy of this could
    report healthy while the actual path fails, which is the opposite of
    useful.
    """
    settings = get_settings()
    resp = httpx.post(
        f"{settings.ollama_base_url}/api/embed",
        json={"model": settings.ollama_embedding_model, "input": text,
              "keep_alive": _KEEP_ALIVE},
        timeout=30.0,
    )
    if resp.status_code == 404:
        # Older Ollama versions use /api/embeddings with a different schema.
        resp = httpx.post(
            f"{settings.ollama_base_url}/api/embeddings",
            json={"model": settings.ollama_embedding_model, "prompt": text,
                  "keep_alive": _KEEP_ALIVE},
            timeout=30.0,
        )
        resp.raise_for_status()
        return resp.json().get("embedding") or []
    resp.raise_for_status()
    embeddings = resp.json().get("embeddings")
    if not embeddings:
        return []
    return embeddings[0] or []


def generate_embedding(text: str) -> list[float] | None:
    """Generate a semantic embedding via Ollama.

    Returns None if Ollama is unreachable, the embedding model isn't pulled,
    or the model's output doesn't match the schema's vector(768). Callers must
    handle None gracefully — clustering falls back to keyword Jaccard.
    """
    settings = get_settings()
    if not settings.ollama_base_url:
        return None

    try:
        vec = _request_embedding(text)
    except Exception:
        logger.warning("Embedding generation failed", exc_info=True)
        return None

    if not vec:
        return None
    if len(vec) != EMBEDDING_DIM:
        logger.warning(
            "Embedding dim mismatch: expected %d, got %d — "
            "check OLLAMA_EMBEDDING_MODEL matches the schema's vector(768)",
            EMBEDDING_DIM, len(vec),
        )
        return None
    return vec


@dataclass(frozen=True)
class EmbeddingHealth:
    """Why semantic clustering is or isn't working.

    `configured` separates "off by design" from "broken": embeddings always
    come from Ollama regardless of which provider handles text generation, so
    an Anthropic-only deployment with no OLLAMA_BASE_URL has no embeddings and
    nothing is wrong. Everything else is a fault worth showing.

    `dimensions` is the field this whole endpoint exists for. A wrong
    OLLAMA_EMBEDDING_MODEL that is pulled and answering is the nastiest of
    the failure modes: every call succeeds, returns the wrong vector width,
    gets dropped by generate_embedding(), and clustering quietly degrades to
    keyword-Jaccard with no symptom anywhere a user would look.
    """

    configured: bool
    model: str | None
    healthy: bool
    expected_dimensions: int = EMBEDDING_DIM
    dimensions: int | None = None
    error: str | None = None

    @property
    def dimension_mismatch(self) -> bool:
        return self.dimensions is not None and self.dimensions != self.expected_dimensions


def probe_embedding_health() -> EmbeddingHealth:
    """Run one real embedding call and report what came back.

    Deliberately reports a dimension mismatch as its own outcome rather than
    folding it into a generic failure: the fix is different (repull/rename the
    model, or migrate the column) and the message can name both numbers.
    """
    settings = get_settings()
    model = settings.ollama_embedding_model or None

    if not settings.ollama_base_url:
        return EmbeddingHealth(
            configured=False,
            model=model,
            healthy=False,
            error="OLLAMA_BASE_URL is not set, so no embeddings are generated "
                  "and clustering uses keyword overlap only.",
        )

    try:
        vec = _request_embedding(_PROBE_TEXT)
    except Exception as exc:
        logger.info("Embedding health probe failed: %s", exc)
        return EmbeddingHealth(
            configured=True, model=model, healthy=False, error=_describe(exc),
        )

    if not vec:
        return EmbeddingHealth(
            configured=True, model=model, healthy=False,
            error=f"Ollama returned an empty embedding for model '{model}'.",
        )

    if len(vec) != EMBEDDING_DIM:
        return EmbeddingHealth(
            configured=True, model=model, healthy=False, dimensions=len(vec),
            error=(
                f"Model '{model}' returns {len(vec)}-dimensional vectors, but the "
                f"database column is vector({EMBEDDING_DIM}). Every embedding is "
                "being discarded and clustering has silently fallen back to "
                "keyword overlap. Switch OLLAMA_EMBEDDING_MODEL back to a "
                f"{EMBEDDING_DIM}-dimension model (the default is "
                "nomic-embed-text), or migrate the column to match."
            ),
        )

    return EmbeddingHealth(
        configured=True, model=model, healthy=True, dimensions=len(vec),
    )


def _describe(exc: Exception) -> str:
    """A one-line reason for the UI. Mirrors services/source_test.py::_describe."""
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 404:
            settings = get_settings()
            return (
                f"Ollama does not have the model "
                f"'{settings.ollama_embedding_model}' — pull it with "
                f"`ollama pull {settings.ollama_embedding_model}`."
            )
        return f"Ollama returned HTTP {status}."
    message = str(exc).strip()
    if message:
        return f"{type(exc).__name__}: {message}"
    return type(exc).__name__
