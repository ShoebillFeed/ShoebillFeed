"""POST /sources/test and services/source_test.py.

Adding a source used to be write-and-wait: a typo'd host, an expired app
password and a wrong CSS selector all present identically (no articles),
and the only feedback was the stale-source badge a week later. This runs
the real fetcher once against a candidate config and reports what it got.
"""

from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.services.fetchers.base import RawNewsItem
# Aliased: pytest would otherwise collect the imported `test_source_config`
# as a test case in this module and error on its required arguments.
from app.services.source_test import PREVIEW_LIMIT
from app.services.source_test import test_source_config as run_source_test


def _raw(n, *, content="Body text", published=True):
    return RawNewsItem(
        title=f"Story {n}",
        url=f"https://a.example/{n}",
        raw_content=content,
        published_at=datetime(2026, 1, 1, tzinfo=timezone.utc) if published else None,
    )


class _FakeFetcher:
    def __init__(self, items=None, exc=None):
        self._items = items or []
        self._exc = exc
        self.config = None

    def fetch(self):
        if self._exc:
            raise self._exc
        return self._items


def _with_fetcher(fetcher):
    return patch("app.services.source_test.get_fetcher", return_value=fetcher)


class TestTestSourceConfig:
    def test_reports_the_full_item_count(self):
        with _with_fetcher(_FakeFetcher([_raw(i) for i in range(12)])):
            result = run_source_test("rss", {"url": "https://a.example/feed"})
        assert result.ok is True
        assert result.item_count == 12
        assert result.error is None

    def test_caps_the_preview_but_not_the_count(self):
        with _with_fetcher(_FakeFetcher([_raw(i) for i in range(12)])):
            result = run_source_test("rss", {"url": "https://a.example/feed"})
        assert len(result.preview) == PREVIEW_LIMIT
        assert result.item_count == 12

    def test_preview_carries_what_the_form_needs_to_show(self):
        with _with_fetcher(_FakeFetcher([_raw(1)])):
            entry = run_source_test("rss", {"url": "u"}).preview[0]
        assert entry["title"] == "Story 1"
        assert entry["url"] == "https://a.example/1"
        assert entry["snippet"] == "Body text"
        assert entry["published_at"] == "2026-01-01T00:00:00+00:00"

    def test_truncates_a_long_body_into_a_snippet(self):
        with _with_fetcher(_FakeFetcher([_raw(1, content="x" * 5000)])):
            entry = run_source_test("rss", {"url": "u"}).preview[0]
        assert len(entry["snippet"]) == 200

    def test_tolerates_a_missing_body_and_date(self):
        item = RawNewsItem(title="T", url="https://a.example/1", raw_content=None, published_at=None)
        with _with_fetcher(_FakeFetcher([item])):
            entry = run_source_test("rss", {"url": "u"}).preview[0]
        assert entry["snippet"] == ""
        assert entry["published_at"] is None

    def test_a_reachable_but_empty_feed_is_a_success_with_zero_items(self):
        # A valid, currently-empty feed is configured correctly; the form
        # should say "0 items", not "broken".
        with _with_fetcher(_FakeFetcher([])):
            result = run_source_test("rss", {"url": "u"})
        assert result.ok is True
        assert result.item_count == 0
        assert result.preview == []
        assert result.error is None

    def test_a_fetch_failure_is_reported_not_raised(self):
        with _with_fetcher(_FakeFetcher(exc=OSError("timed out"))):
            result = run_source_test("rss", {"url": "u"})
        assert result.ok is False
        assert result.item_count == 0
        assert "timed out" in result.error

    def test_prepends_the_exception_type_to_an_opaque_message(self):
        with _with_fetcher(_FakeFetcher(exc=OSError("timed out"))):
            result = run_source_test("rss", {"url": "u"})
        assert result.error == "OSError: timed out"

    def test_passes_a_written_valueerror_through_verbatim(self):
        # RSSFetcher raises a full sentence that names the fix; wrapping it
        # in "ValueError:" would only add noise.
        written = (
            "'https://a.example' is not a valid RSS/Atom feed and no feed link "
            "was found on the page."
        )
        with _with_fetcher(_FakeFetcher(exc=ValueError(written))):
            result = run_source_test("rss", {"url": "u"})
        assert result.error == written

    def test_falls_back_to_the_type_name_for_a_blank_message(self):
        with _with_fetcher(_FakeFetcher(exc=KeyError())):
            result = run_source_test("reddit", {})
        assert result.error == "KeyError"

    def test_raises_for_an_unregistered_source_type(self):
        # Not a fetch failure -- the request itself is unusable, so the
        # route turns this into a 422 rather than ok=false.
        with pytest.raises(ValueError):
            run_source_test("carrier-pigeon", {})

    def test_hands_the_config_to_the_fetcher_untouched(self):
        config = {"url": "https://a.example/feed", "fetch_full_articles": "false"}
        with patch("app.services.source_test.get_fetcher") as get_fetcher:
            get_fetcher.return_value = _FakeFetcher([])
            run_source_test("rss", config)
        get_fetcher.assert_called_once_with("rss", config)


def _post(client, source_type="rss", config=None):
    return client.post("/api/sources/test", json={"source_type": source_type, "config": config or {}})


class TestTestSourceEndpoint:
    def test_requires_auth(self, client):
        assert _post(client).status_code == 401

    def test_returns_the_preview_as_json(self, auth_client):
        with _with_fetcher(_FakeFetcher([_raw(1), _raw(2)])):
            resp = _post(auth_client, config={"url": "https://a.example/feed"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["item_count"] == 2
        assert [p["title"] for p in body["preview"]] == ["Story 1", "Story 2"]

    def test_a_broken_source_is_200_with_ok_false(self, auth_client):
        # The form renders this next to the fields, so it must not be an
        # HTTP error the axios client would throw on.
        with _with_fetcher(_FakeFetcher(exc=ValueError("Feed URL is required"))):
            resp = _post(auth_client, config={})
        assert resp.status_code == 200
        assert resp.json()["ok"] is False
        assert resp.json()["error"] == "Feed URL is required"

    def test_422s_for_an_unknown_source_type(self, auth_client):
        resp = _post(auth_client, source_type="carrier-pigeon")
        assert resp.status_code == 422

    def test_persists_nothing(self, auth_client, db_session):
        from app.models import Source

        with _with_fetcher(_FakeFetcher([_raw(1)])):
            _post(auth_client, config={"url": "https://a.example/feed"})
        assert db_session.scalars(
            Source.__table__.select().where(Source.user_id == auth_client.current_user.id)
        ).all() == []

    def test_refuses_to_fetch_a_scraper_url_robots_disallows(self, auth_client):
        # Same gate as create_source: a test run is still a real request to
        # someone else's server.
        with patch("app.services.fetchers.scraper.robots_allowed", return_value=False):
            resp = _post(auth_client, source_type="scraper", config={"url": "https://a.example/news"})
        assert resp.status_code == 403

    def test_tests_an_allowed_scraper_url(self, auth_client):
        with patch("app.services.fetchers.scraper.robots_allowed", return_value=True):
            with _with_fetcher(_FakeFetcher([_raw(1)])):
                resp = _post(auth_client, source_type="scraper", config={"url": "https://a.example/news"})
        assert resp.status_code == 200
        assert resp.json()["ok"] is True
