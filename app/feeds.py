"""RSS 2.0 and Atom parsing for the bundled fixtures. No network access."""

from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

from defusedxml.ElementTree import fromstring
from pydantic import ValidationError

from .models import ItemIn, normalize_tag

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures"
FIXTURES = {"research.xml": "RSS 2.0", "articles.xml": "Atom 1.0"}
MAX_FEED_BYTES = 1_000_000
ATOM = "{http://www.w3.org/2005/Atom}"


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skipping = 0

    def handle_starttag(self, tag, attrs):
        self.skipping += tag in ("script", "style")

    def handle_endtag(self, tag):
        self.skipping -= tag in ("script", "style") and self.skipping > 0

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(data)


def plain_text(html: str) -> str:
    parser = _TextOnly()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.parts).split())


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    for parse in (datetime.fromisoformat, parsedate_to_datetime):
        try:
            return parse(value)
        except (TypeError, ValueError):
            continue
    return None


def _tags(values) -> list[str]:
    tags = []
    for value in values:
        try:
            tags.append(normalize_tag(value or ""))
        except ValueError:
            continue
    return tags[:10]


def parse_feed(data: bytes) -> tuple[list[ItemIn], int]:
    """Return (valid items, number of rejected entries)."""
    if len(data) > MAX_FEED_BYTES:
        raise ValueError("feed is too large")
    root = fromstring(data, forbid_dtd=True)
    if root.tag == "rss":
        source = root.findtext("channel/title", "")
        entries = [
            dict(url=e.findtext("link", ""), title=e.findtext("title", ""),
                 summary=e.findtext("description", ""),
                 published_at=_date(e.findtext("pubDate")),
                 tags=_tags(c.text for c in e.findall("category")))
            for e in root.findall("channel/item")
        ]
    elif root.tag == f"{ATOM}feed":
        source = root.findtext(f"{ATOM}title", "")
        entries = [
            dict(url=next((link.get("href", "") for link in e.findall(f"{ATOM}link")
                           if link.get("rel", "alternate") == "alternate"), ""),
                 title=e.findtext(f"{ATOM}title", ""),
                 summary=e.findtext(f"{ATOM}summary", ""),
                 published_at=_date(e.findtext(f"{ATOM}published")
                                    or e.findtext(f"{ATOM}updated")),
                 tags=_tags(c.get("term") for c in e.findall(f"{ATOM}category")))
            for e in root.findall(f"{ATOM}entry")
        ]
    else:
        raise ValueError("not an RSS 2.0 or Atom feed")

    items, rejected = [], 0
    for entry in entries:
        entry["summary"] = plain_text(entry["summary"])[:5000]
        try:
            items.append(ItemIn(source=source[:100], **entry))
        except ValidationError:
            rejected += 1
    return items, rejected


def load_fixture(name: str) -> tuple[list[ItemIn], int]:
    if name not in FIXTURES:
        raise KeyError(name)
    return parse_feed((FIXTURE_DIR / name).read_bytes())
