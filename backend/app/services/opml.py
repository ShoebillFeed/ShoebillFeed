"""OPML import/export for feed sources.

OPML is how people arrive from another reader (Feedly, Inoreader,
NetNewsWire, miniflux) and how they leave for one, so it is the format that
decides whether switching to Shoebill costs an afternoon of re-typing URLs.
The existing JSON `/sources/export` round-trips Shoebill-to-Shoebill
perfectly but no other reader can read or write it.

Scope limit, deliberate: only `rss` and `atom` sources are representable.
An OPML outline carries a feed URL and a label, and that is the whole of it
-- there is nowhere to put a subreddit's credentials, an IMAP mailbox, a
scraper's CSS selectors or an arXiv query. Those types are skipped on
export (and the caller is told how many, so the UI can say so) rather than
emitted as outlines that no reader, Shoebill included, could act on.

Folder structure is dropped in both directions. Most readers use nested
outlines as user-assigned categories; Shoebill's categories are
LLM-assigned per article and have no relationship to which source an
article came from, so mapping folders onto them would invent a meaning the
file does not have. Nested outlines are still *read* on import -- the tree
is walked to any depth, the grouping is simply not retained.

Built on stdlib xml.etree: OPML 2.0 is a shallow schema (head/title plus a
flat-or-nested body of outline elements) and parsing is defusedxml-free
only because `parse_opml` is handed bytes the user themselves uploaded,
with entity expansion left at ElementTree's default of off.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone

# The only source types whose entire config is a feed URL, and so the only
# ones an OPML outline can round-trip without losing information.
OPML_SOURCE_TYPES = ("rss", "atom")

_DEFAULT_TITLE = "Shoebill Feed subscriptions"


class OPMLParseError(ValueError):
    """The upload was not usable OPML."""


@dataclass(frozen=True)
class OPMLFeed:
    """One importable outline: a feed URL plus the label to name it."""

    name: str
    url: str
    source_type: str


def build_opml(sources, *, title: str = _DEFAULT_TITLE) -> str:
    """Serialize the rss/atom members of `sources` as an OPML 2.0 document.

    Callers that need to report what was left out should filter with
    `exportable_sources` first and compare lengths; this function silently
    ignores anything it cannot represent so it can be handed a raw list.
    """
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = title
    ET.SubElement(head, "dateCreated").text = _rfc822(datetime.now(timezone.utc))
    body = ET.SubElement(opml, "body")

    for source in exportable_sources(sources):
        url = (source.config or {}).get("url", "")
        # Both text and title: readers disagree about which one they show,
        # and the spec's own examples set both.
        ET.SubElement(
            body,
            "outline",
            {
                "type": "rss",  # OPML's type vocabulary has no "atom"
                "text": source.name,
                "title": source.name,
                "xmlUrl": url,
            },
        )

    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(opml, encoding="unicode") + "\n"


def exportable_sources(sources) -> list:
    """The subset of `sources` an OPML outline can carry without loss."""
    return [
        s
        for s in sources
        if s.source_type in OPML_SOURCE_TYPES and (s.config or {}).get("url")
    ]


def parse_opml(data: bytes | str) -> list[OPMLFeed]:
    """Extract every feed outline from an OPML document, at any nesting depth.

    Outlines without an `xmlUrl` are folders (or decorative), and are walked
    through rather than returned. Duplicate URLs within one file collapse to
    the first occurrence -- exports from readers that put the same feed in
    two folders are common, and importing it twice would create two sources
    pointing at one feed.
    """
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise OPMLParseError(f"Not valid XML: {exc}") from exc

    # Accept a bare <body>/<outline> fragment too; some exporters omit the
    # <opml> wrapper, and rejecting those buys nothing.
    if root.tag not in ("opml", "body", "outline"):
        raise OPMLParseError(f"Expected an <opml> document, found <{root.tag}>")

    feeds: list[OPMLFeed] = []
    seen: set[str] = set()

    for outline in root.iter("outline"):
        url = (outline.get("xmlUrl") or "").strip()
        if not url:
            continue  # a folder, or an outline with no feed attached
        key = url.lower()
        if key in seen:
            continue
        seen.add(key)

        name = (outline.get("text") or outline.get("title") or "").strip()
        if not name:
            name = url  # better a URL in the list than an unnamed row

        # OPML's `type` is conventionally "rss" even for Atom feeds, and
        # feedparser handles both transparently anyway (AtomFetcher is a
        # bare subclass of RSSFetcher), so the declared type is only
        # honoured when it actually says "atom".
        declared = (outline.get("type") or "").strip().lower()
        source_type = "atom" if declared == "atom" else "rss"

        feeds.append(OPMLFeed(name=name, url=url, source_type=source_type))

    return feeds


def _rfc822(moment: datetime) -> str:
    """OPML's dateCreated is an RFC 822 date, same as RSS pubDate."""
    from email.utils import format_datetime

    return format_datetime(moment)
