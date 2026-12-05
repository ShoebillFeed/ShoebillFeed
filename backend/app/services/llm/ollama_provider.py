import json
import httpx

from app.services.llm.usage import record_request
from app.services.llm.base import (
    LLMProvider, ProcessedResult, ClusterResult, NewsletterResult,
    SYSTEM_PROMPT, SOCIAL_SYSTEM_PROMPT, CLUSTER_SYSTEM_PROMPT, NEWSLETTER_SYSTEM_PROMPT,
    parse_llm_response, parse_cluster_response, parse_newsletter_response,
    language_suffix,
)


# Ollama keeps one loaded copy of a model per context size, so a request
# asking for a num_ctx it hasn't currently got loaded evicts and reloads the
# model -- seconds of pure overhead per article, and the model doesn't stay
# warm for the next one either. Sizing the window from the prompt (below)
# produced a *unique* value for essentially every request (4773, 4782,
# 4785...), so the serialized `process` queue reloaded the model on nearly
# every item. Rounding up to a bucket keeps the window large enough while
# collapsing a feed's worth of near-identical prompts onto a handful of
# actually-reused sizes. 2048 is Ollama's own conventional block size and
# divides the 4096 floor evenly, so every value this returns is a multiple
# of it.
_NUM_CTX_BUCKET = 2048
_NUM_CTX_FLOOR = 4096


def _num_ctx_for(system: str, user: str, max_tokens: int) -> int:
    """Ollama does not grow num_ctx to fit the prompt automatically -- a
    model's default context window (often 2048, and not always big enough
    even for e.g. the podcast script prompt's story content) silently
    truncates or empties the response when system+user text plus the
    requested output exceeds it, instead of erroring. ~3 chars/token is a
    deliberately conservative estimate (real English text averages closer to
    4) so this errs toward a larger window rather than an exact one.

    The result is rounded *up* to _NUM_CTX_BUCKET so repeated calls reuse a
    loaded model instead of forcing a reload per request; rounding up never
    shrinks the window below what the estimate asked for, so it cannot
    reintroduce the truncation this function exists to prevent.
    """
    estimated_prompt_tokens = (len(system) + len(user)) // 3
    needed = estimated_prompt_tokens + max_tokens + 512
    bucketed = -(-needed // _NUM_CTX_BUCKET) * _NUM_CTX_BUCKET
    return max(_NUM_CTX_FLOOR, bucketed)


# Conservative (slow-CPU) generation speed estimate, seconds per output token.
_SECONDS_PER_TOKEN_ESTIMATE = 0.2


def _timeout_for(max_tokens: int, floor: float) -> float:
    """Generation time scales with the requested output length, especially
    on CPU-only hosts -- a fixed client timeout sized for small
    classification calls gets hit by larger generations (e.g. the podcast
    script). This was most visible once _num_ctx_for started sizing the
    context window correctly: calls that used to fail fast with a
    silently-truncated response now actually run to completion, which takes
    real time. Real hardware is often faster than this estimate, which just
    means the request returns well before the deadline.
    """
    return max(floor, max_tokens * _SECONDS_PER_TOKEN_ESTIMATE)


def _qualified_model(model: str) -> str:
    """Ollama resolves a bare model name to its ":latest" tag, and /api/tags
    always reports the fully-qualified form -- so compare on that rather
    than the raw configured string, or `OLLAMA_MODEL=qwen3` would never
    match the installed `qwen3:latest`."""
    return model if ":" in model else f"{model}:latest"


class OllamaProvider(LLMProvider):
    provider_name = "ollama"

    # Keep the model resident in VRAM between requests so the ~2-3s weight-load
    # cost isn't paid again on the first call of each processing batch (default
    # Ollama keep_alive is 5 minutes, shorter than the 15-minute process schedule).
    KEEP_ALIVE = "30m"

    def __init__(self, base_url: str, model: str = "qwen3:8b", timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.model_name = model
        self.default_timeout = float(timeout)
        self.client = httpx.Client(timeout=self.default_timeout)
        # Set once a `think: true` request 400s -- some models (e.g. gemma3)
        # don't support Ollama's think/no-think toggle at all, so every call
        # that opts into it would otherwise fail once and pay a full extra
        # round-trip on *every single request* for the life of the process,
        # not just the first. get_llm_provider() is lru_cached per process
        # (see llm/factory.py), so this instance -- and the flag -- lives
        # for the whole worker's lifetime, same scope the cache assumes.
        self._think_unsupported = False

    def _post(self, payload: dict, timeout: float | None = None) -> dict:
        kw = {"timeout": timeout} if timeout is not None else {}
        if self._think_unsupported and payload.get("think"):
            payload = {**payload, "think": False}
        resp = self.client.post(f"{self.base_url}/api/generate", json=payload, **kw)
        if resp.status_code == 400 and payload.get("think"):
            self._think_unsupported = True
            payload = {**payload, "think": False}
            resp = self.client.post(f"{self.base_url}/api/generate", json=payload, **kw)
        resp.raise_for_status()
        # After raise_for_status, so a call the model never answered isn't
        # counted as one it handled. The think-retry above is one logical
        # request, not two, and is counted once for the same reason.
        record_request(self.model)
        data = resp.json()

        # Some thinking models emit the whole answer into `thinking` and
        # leave `response` empty -- confirmed on Ollama 0.30.10 with
        # qwen3:4b, where every `think: true` call (process_item's, i.e. the
        # main per-article path) comes back 200 with done_reason "stop",
        # an empty `response`, and the requested JSON sitting in `thinking`.
        # The 400-based _think_unsupported fallback above cannot catch this:
        # there is no error, just an empty answer that parse_llm_response
        # then fails on for every single item. Note this is model-specific,
        # not family-wide -- qwen3:8b answers in `response` normally, which
        # is why the documented default never surfaced it.
        if not (data.get("response") or "").strip():
            thinking = (data.get("thinking") or "").strip()
            if thinking:
                data["response"] = thinking

        return data

    def _complete(self, system: str, user: str, max_tokens: int = 512) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "keep_alive": self.KEEP_ALIVE,
            "format": "json",
            "system": system,
            "prompt": user,
            "options": {
                "num_predict": max_tokens,
                "num_ctx": _num_ctx_for(system, user, max_tokens),
                "temperature": 0.1,
            },
        }
        return self._post(payload, timeout=_timeout_for(max_tokens, self.default_timeout))["response"]

    def process_item(self, title, content, categories, max_content_chars=1500, social_post=False, output_language=None) -> ProcessedResult:
        truncated = (content or title)[:max_content_chars]
        known = [c["name"] for c in categories]
        prompt_template = SOCIAL_SYSTEM_PROMPT if social_post else SYSTEM_PROMPT
        system = prompt_template.format(categories_json=json.dumps(categories)) + language_suffix(output_language, translate_title=not social_post)
        user = f"Post: {truncated}" if social_post else f"Title: {title}\n\nContent: {truncated}"

        payload = {
            "model": self.model,
            "stream": False,
            "think": True,
            "keep_alive": self.KEEP_ALIVE,
            "format": "json",
            "system": system,
            "prompt": user,
            "options": {
                "num_predict": 1024,
                "num_ctx": _num_ctx_for(system, user, 1024),
                "temperature": 0.1,
            },
        }
        response = self._post(payload, timeout=_timeout_for(1024, self.default_timeout))["response"]
        result = parse_llm_response(response, known, social_post=social_post)
        result.provider_name = self.provider_name
        result.model_name = self.model_name
        return result

    def process_cluster(self, items, categories, max_content_chars=1200, output_language=None) -> ClusterResult:
        known = [c["name"] for c in categories]
        system = CLUSTER_SYSTEM_PROMPT.format(categories_json=json.dumps(categories)) + language_suffix(output_language)

        parts = []
        for i, item in enumerate(items):
            content = (item.get("content") or item["title"])[:max_content_chars]
            parts.append(f"Item {i} (Source: {item['source_name']}):\nTitle: {item['title']}\nContent: {content}")

        user = "\n\n".join(parts)
        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "keep_alive": self.KEEP_ALIVE,
            "format": "json",
            "system": system,
            "prompt": user,
            "options": {
                "num_predict": 2048,
                "num_ctx": _num_ctx_for(system, user, 2048),
                "temperature": 0.1,
            },
        }
        response = self._post(payload, timeout=_timeout_for(2048, self.default_timeout))["response"]
        result = parse_cluster_response(response, len(items), known)
        result.provider_name = self.provider_name
        result.model_name = self.model_name
        return result

    def extract_newsletter_items(self, content: str, categories: list[dict], output_language=None) -> NewsletterResult:
        known = [c["name"] for c in categories]
        system = NEWSLETTER_SYSTEM_PROMPT.format(categories_json=json.dumps(categories, ensure_ascii=False)) + language_suffix(output_language)
        user = f"Newsletter content:\n\n{content[:8000]}"
        payload = {
            "model": self.model,
            "stream": False,
            "think": False,
            "keep_alive": self.KEEP_ALIVE,
            "format": "json",
            "system": system,
            "prompt": user,
            "options": {
                "num_predict": 4096,
                "num_ctx": _num_ctx_for(system, user, 4096),
                "temperature": 0.1,
            },
        }
        response = self._post(payload, timeout=_timeout_for(4096, self.default_timeout))["response"]
        result = parse_newsletter_response(response, known)
        result.provider_name = self.provider_name
        result.model_name = self.model_name
        return result

    def __del__(self):
        try:
            self.client.close()
        except Exception:
            pass

    def health_check(self) -> bool:
        try:
            resp = self.client.get(f"{self.base_url}/api/tags", timeout=5.0)
            if resp.status_code != 200:
                return False
            # A reachable daemon isn't enough. If OLLAMA_MODEL was never
            # pulled on that host, every real call 404s with "model not
            # found" while this check stayed green -- the single most common
            # way an Ollama deployment is broken while looking fine.
            # /api/tags already lists what's installed, so verifying it here
            # costs no extra request.
            installed = {
                _qualified_model(m.get("name", ""))
                for m in resp.json().get("models", [])
            }
            return _qualified_model(self.model) in installed
        except Exception:
            return False
