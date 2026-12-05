"""Dry-run a source's configuration before it is saved.

Adding a source was previously write-and-wait: you filled in a URL, a
subreddit or an IMAP mailbox, saved, and found out whether any of it was
right somewhere between five minutes and an hour later -- or, for a quiet
feed, only when the stale-source badge appeared a week on (see
`api/sources.py::_is_stale`). A wrong selector, a typo'd host or an expired
app password all look identical from the outside: no articles.

This runs the real fetcher once against a candidate config and hands back
what it produced, persisting nothing. The generic counterpart to
`scraper_assist.suggest_scraper_config`, which already previewed items but
only for `scraper` sources and only as a side effect of asking the LLM to
guess selectors.

A failure here is *data*, not an HTTP error: the form wants to render "that
didn't work, because X" next to the fields, so `test_source_config` returns
`ok=False` with a message rather than raising. The one exception is a
genuinely unusable request (unknown source type), which the route rejects.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field

from app.services.fetchers.base import get_fetcher

logger = logging.getLogger(__name__)

PREVIEW_LIMIT = 5

# Enough of the body to tell "this is the article" from "this is a cookie
# banner", short enough that the response stays small for a 100-item feed.
_SNIPPET_CHARS = 200


@dataclass
class SourceTestResult:
    ok: bool
    item_count: int = 0
    preview: list[dict] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def test_source_config(source_type: str, config: dict) -> SourceTestResult:
    """Fetch once with `config` and report what came back.

    Raises ValueError only when `source_type` has no registered fetcher --
    every other failure (network, auth, bad selector, malformed feed) is
    reported through the result, since those are exactly what the caller is
    testing for.
    """
    fetcher = get_fetcher(source_type, config)  # ValueError on unknown type

    try:
        items = fetcher.fetch()
    except Exception as exc:
        # Deliberately broad: fetchers wrap a dozen libraries (feedparser,
        # praw, imaplib, httpx, atproto) with no shared exception base, and
        # "it didn't work, here's why" is the whole point of this call.
        logger.info("Source test failed for %s: %s", source_type, exc)
        return SourceTestResult(ok=False, error=_describe(exc))

    return SourceTestResult(
        ok=True,
        item_count=len(items),
        preview=[
            {
                "title": item.title,
                "url": item.url,
                "snippet": (item.raw_content or "")[:_SNIPPET_CHARS].strip(),
                "published_at": item.published_at.isoformat() if item.published_at else None,
            }
            for item in items[:PREVIEW_LIMIT]
        ],
    )


def _describe(exc: Exception) -> str:
    """A message worth showing in a form field.

    Several fetchers raise ValueError with a full sentence already written
    for exactly this situation (RSSFetcher's "not a valid RSS/Atom feed and
    no feed link was found on the page" names the fix), so those pass
    through verbatim. Anything else gets its exception type prepended --
    a bare `timed out` or an empty `KeyError` message says nothing on its
    own.
    """
    message = str(exc).strip()
    if isinstance(exc, ValueError) and message:
        return message
    if message:
        return f"{type(exc).__name__}: {message}"
    return type(exc).__name__
