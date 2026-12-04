"""OPML import/export (services/opml.py, /sources/export.opml + import.opml).

OPML is the format every other reader speaks, so it is what decides whether
moving an existing subscription list into Shoebill costs an afternoon. Only
rss/atom round-trip; see the module docstring for why the other source
types cannot.
"""

import uuid
import xml.etree.ElementTree as ET

import pytest

from app.models import Source
from app.services.opml import (
    OPMLParseError,
    OPMLFeed,
    build_opml,
    exportable_sources,
    parse_opml,
)


class _FakeSource:
    def __init__(self, name, source_type, config):
        self.name = name
        self.source_type = source_type
        self.config = config


class TestBuildOPML:
    def test_emits_an_outline_per_feed(self):
        doc = build_opml([
            _FakeSource("Heise", "rss", {"url": "https://heise.de/rss.xml"}),
            _FakeSource("LWN", "atom", {"url": "https://lwn.net/headlines/newrss"}),
        ])
        root = ET.fromstring(doc)
        outlines = root.findall("./body/outline")
        assert [o.get("xmlUrl") for o in outlines] == [
            "https://heise.de/rss.xml",
            "https://lwn.net/headlines/newrss",
        ]
        # Readers disagree on which attribute they display, so both are set.
        assert [o.get("text") for o in outlines] == ["Heise", "LWN"]
        assert [o.get("title") for o in outlines] == ["Heise", "LWN"]

    def test_declares_opml_2_and_a_title(self):
        root = ET.fromstring(build_opml([], title="My feeds"))
        assert root.get("version") == "2.0"
        assert root.findtext("./head/title") == "My feeds"

    def test_uses_rss_as_the_type_even_for_atom(self):
        # OPML's type vocabulary has no "atom" value; readers expect "rss".
        root = ET.fromstring(build_opml([_FakeSource("LWN", "atom", {"url": "https://lwn.net/f"})]))
        assert root.find("./body/outline").get("type") == "rss"

    def test_skips_source_types_opml_cannot_express(self):
        doc = build_opml([
            _FakeSource("Heise", "rss", {"url": "https://heise.de/rss.xml"}),
            _FakeSource("r/python", "reddit", {"subreddit": "python"}),
            _FakeSource("Inbox", "email", {"host": "imap.example", "username": "a"}),
            _FakeSource("HN", "scraper", {"url": "https://news.ycombinator.com", "item_selector": "tr"}),
            _FakeSource("Papers", "arxiv", {"query": "cs.LG"}),
        ])
        outlines = ET.fromstring(doc).findall("./body/outline")
        assert [o.get("text") for o in outlines] == ["Heise"]

    def test_skips_a_url_less_feed_source(self):
        doc = build_opml([_FakeSource("Broken", "rss", {})])
        assert ET.fromstring(doc).findall("./body/outline") == []

    def test_is_wellformed_with_no_sources(self):
        root = ET.fromstring(build_opml([]))
        assert root.find("./body") is not None

    def test_escapes_markup_in_a_source_name(self):
        doc = build_opml([_FakeSource('A & B <feed>', "rss", {"url": "https://a.example/f"})])
        assert ET.fromstring(doc).find("./body/outline").get("text") == "A & B <feed>"

    def test_round_trips_through_the_parser(self):
        sources = [
            _FakeSource("Heise", "rss", {"url": "https://heise.de/rss.xml"}),
            _FakeSource("LWN", "atom", {"url": "https://lwn.net/headlines/newrss"}),
        ]
        parsed = parse_opml(build_opml(sources))
        assert [(f.name, f.url) for f in parsed] == [
            ("Heise", "https://heise.de/rss.xml"),
            ("LWN", "https://lwn.net/headlines/newrss"),
        ]


class TestExportableSources:
    def test_keeps_only_url_backed_feed_types(self):
        kept = exportable_sources([
            _FakeSource("Heise", "rss", {"url": "https://heise.de/rss.xml"}),
            _FakeSource("LWN", "atom", {"url": "https://lwn.net/f"}),
            _FakeSource("r/python", "reddit", {"subreddit": "python"}),
        ])
        assert [s.name for s in kept] == ["Heise", "LWN"]


_FEEDLY_STYLE = """<?xml version="1.0" encoding="UTF-8"?>
<opml version="1.0">
  <head><title>subscriptions</title></head>
  <body>
    <outline text="Tech" title="Tech">
      <outline type="rss" text="Heise" title="Heise"
               xmlUrl="https://heise.de/rss.xml" htmlUrl="https://heise.de"/>
      <outline type="rss" text="LWN" title="LWN" xmlUrl="https://lwn.net/headlines/newrss"/>
    </outline>
    <outline text="Science" title="Science">
      <outline type="rss" text="Nature" title="Nature" xmlUrl="https://nature.com/rss"/>
    </outline>
  </body>
</opml>
"""


class TestParseOPML:
    def test_walks_nested_folders_to_any_depth(self):
        feeds = parse_opml(_FEEDLY_STYLE)
        assert [f.name for f in feeds] == ["Heise", "LWN", "Nature"]

    def test_drops_folder_outlines_that_have_no_feed_url(self):
        # "Tech"/"Science" are folders; they must not become sources.
        assert all(f.url for f in parse_opml(_FEEDLY_STYLE))
        assert "Tech" not in [f.name for f in parse_opml(_FEEDLY_STYLE)]

    def test_collapses_a_feed_listed_in_two_folders(self):
        doc = """<opml version="2.0"><body>
          <outline text="A"><outline type="rss" text="Heise" xmlUrl="https://heise.de/rss.xml"/></outline>
          <outline text="B"><outline type="rss" text="Heise copy" xmlUrl="https://heise.de/rss.xml"/></outline>
        </body></opml>"""
        feeds = parse_opml(doc)
        assert len(feeds) == 1
        assert feeds[0].name == "Heise"  # first occurrence wins

    def test_dedupes_case_insensitively(self):
        doc = """<opml version="2.0"><body>
          <outline type="rss" text="A" xmlUrl="https://Heise.de/RSS.xml"/>
          <outline type="rss" text="B" xmlUrl="https://heise.de/rss.xml"/>
        </body></opml>"""
        assert len(parse_opml(doc)) == 1

    def test_honours_an_explicit_atom_type(self):
        doc = '<opml version="2.0"><body><outline type="atom" text="A" xmlUrl="https://a.example/f"/></body></opml>'
        assert parse_opml(doc)[0].source_type == "atom"

    def test_defaults_to_rss_when_type_is_missing_or_odd(self):
        doc = """<opml version="2.0"><body>
          <outline text="A" xmlUrl="https://a.example/1"/>
          <outline type="link" text="B" xmlUrl="https://a.example/2"/>
        </body></opml>"""
        assert [f.source_type for f in parse_opml(doc)] == ["rss", "rss"]

    def test_falls_back_from_text_to_title(self):
        doc = '<opml version="2.0"><body><outline title="Only title" xmlUrl="https://a.example/f"/></body></opml>'
        assert parse_opml(doc)[0].name == "Only title"

    def test_names_an_unlabelled_feed_after_its_url(self):
        doc = '<opml version="2.0"><body><outline xmlUrl="https://a.example/f"/></body></opml>'
        assert parse_opml(doc)[0].name == "https://a.example/f"

    def test_strips_surrounding_whitespace(self):
        doc = '<opml version="2.0"><body><outline text="  A  " xmlUrl="  https://a.example/f  "/></body></opml>'
        feed = parse_opml(doc)[0]
        assert feed == OPMLFeed(name="A", url="https://a.example/f", source_type="rss")

    def test_accepts_a_bare_body_fragment(self):
        doc = '<body><outline type="rss" text="A" xmlUrl="https://a.example/f"/></body>'
        assert len(parse_opml(doc)) == 1

    def test_accepts_bytes(self):
        assert len(parse_opml(_FEEDLY_STYLE.encode())) == 3

    def test_rejects_malformed_xml(self):
        with pytest.raises(OPMLParseError):
            parse_opml("<opml><body><outline></body>")

    def test_rejects_a_document_that_is_not_opml(self):
        with pytest.raises(OPMLParseError):
            parse_opml("<rss version='2.0'><channel><title>x</title></channel></rss>")

    def test_returns_empty_for_an_opml_with_no_feeds(self):
        assert parse_opml('<opml version="2.0"><body/></opml>') == []


def _source(db_session, user_id, name, source_type="rss", url="https://a.example/feed"):
    src = Source(id=uuid.uuid4(), user_id=user_id, name=name, source_type=source_type,
                 config={"url": url} if url else {}, is_active=True)
    db_session.add(src)
    db_session.flush()
    return src


class TestExportEndpoint:
    def test_requires_auth(self, client):
        assert client.get("/api/sources/export.opml").status_code == 401

    def test_serves_a_downloadable_opml_document(self, auth_client, db_session):
        _source(db_session, auth_client.current_user.id, "Heise", url="https://heise.de/rss.xml")
        db_session.commit()

        resp = auth_client.get("/api/sources/export.opml")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/x-opml")
        assert "attachment" in resp.headers["content-disposition"]
        assert ".opml" in resp.headers["content-disposition"]
        root = ET.fromstring(resp.text)
        assert [o.get("xmlUrl") for o in root.findall("./body/outline")] == ["https://heise.de/rss.xml"]

    def test_does_not_leak_another_users_sources(self, auth_client, db_session, make_user):
        other = make_user(username="bob")
        _source(db_session, other.id, "Theirs", url="https://b.example/feed")
        _source(db_session, auth_client.current_user.id, "Mine", url="https://a.example/feed")
        db_session.commit()

        root = ET.fromstring(auth_client.get("/api/sources/export.opml").text)
        assert [o.get("text") for o in root.findall("./body/outline")] == ["Mine"]

    def test_is_not_shadowed_by_the_source_detail_route(self, auth_client, db_session):
        # /{source_id} is declared later in the router and expects a UUID;
        # a 422 here would mean export.opml fell through to it.
        assert auth_client.get("/api/sources/export.opml").status_code == 200


def _upload(client, body, filename="subs.opml"):
    return client.post(
        "/api/sources/import.opml",
        files={"file": (filename, body if isinstance(body, bytes) else body.encode(), "text/x-opml")},
    )


class TestImportEndpoint:
    def test_requires_auth(self, client):
        assert _upload(client, _FEEDLY_STYLE).status_code == 401

    def test_creates_a_source_per_feed(self, auth_client, db_session):
        resp = _upload(auth_client, _FEEDLY_STYLE)
        assert resp.status_code == 201
        assert sorted(s["name"] for s in resp.json()) == ["Heise", "LWN", "Nature"]

        stored = db_session.scalars(
            Source.__table__.select().where(Source.user_id == auth_client.current_user.id)
        ).all()
        assert len(stored) == 3

    def test_stores_the_feed_url_in_config(self, auth_client):
        body = _upload(auth_client, _FEEDLY_STYLE).json()
        heise = next(s for s in body if s["name"] == "Heise")
        assert heise["config"] == {"url": "https://heise.de/rss.xml"}
        assert heise["source_type"] == "rss"

    def test_skips_feeds_already_subscribed_by_url(self, auth_client, db_session):
        _source(db_session, auth_client.current_user.id, "Heise under another name",
                url="https://heise.de/rss.xml")
        db_session.commit()

        created = _upload(auth_client, _FEEDLY_STYLE).json()
        assert sorted(s["name"] for s in created) == ["LWN", "Nature"]

    def test_is_idempotent_across_two_runs(self, auth_client):
        first = _upload(auth_client, _FEEDLY_STYLE).json()
        second = _upload(auth_client, _FEEDLY_STYLE).json()
        assert len(first) == 3
        assert second == []

    def test_another_users_subscription_does_not_block_the_import(self, auth_client, db_session, make_user):
        other = make_user(username="bob")
        _source(db_session, other.id, "Heise", url="https://heise.de/rss.xml")
        db_session.commit()

        created = _upload(auth_client, _FEEDLY_STYLE).json()
        assert len(created) == 3

    def test_422s_on_an_empty_upload(self, auth_client):
        assert _upload(auth_client, b"").status_code == 422

    def test_422s_on_malformed_xml(self, auth_client):
        assert _upload(auth_client, "<opml><body>").status_code == 422

    def test_422s_when_the_file_holds_no_feeds(self, auth_client):
        assert _upload(auth_client, '<opml version="2.0"><body/></opml>').status_code == 422

    def test_round_trips_an_export(self, auth_client, db_session):
        _source(db_session, auth_client.current_user.id, "Heise", url="https://heise.de/rss.xml")
        _source(db_session, auth_client.current_user.id, "LWN", source_type="atom",
                url="https://lwn.net/headlines/newrss")
        db_session.commit()
        exported = auth_client.get("/api/sources/export.opml").text

        # Re-importing one's own export must add nothing.
        assert _upload(auth_client, exported).json() == []
