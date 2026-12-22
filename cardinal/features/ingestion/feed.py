from dataclasses import dataclass
from urllib.parse import quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree


class FeedError(ValueError):
    pass


@dataclass(frozen=True)
class FeedItem:
    title: str
    infohash: str | None
    torrent_url: str | None
    guid: str | None

    def download_source(self):
        if self.infohash:
            return f"magnet:?xt=urn:btih:{self.infohash}&dn={quote(self.title)}"
        if self.torrent_url:
            return self.torrent_url
        if self.guid and self.guid.lower().endswith(".torrent"):
            return self.guid
        raise FeedError("آیتم فید منبع دانلود قابل استفاده ندارد.")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _text(item, name):
    for child in item:
        if _local(child.tag) == name:
            value = (child.text or "").strip()
            if value:
                return value
    return None


def _infohash(value):
    if not value:
        return None
    candidate = value.strip().lower()
    if len(candidate) == 40 and all(char in "0123456789abcdef" for char in candidate):
        return candidate
    return None


def parse(document):
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError as exc:
        raise FeedError("فید RSS قابل تجزیه نیست.") from exc
    items = []
    for element in root.iter():
        if _local(element.tag) != "item":
            continue
        title = _text(element, "title")
        if not title:
            continue
        torrent_url = None
        for child in element:
            name = _local(child.tag)
            if name == "enclosure":
                torrent_url = (child.get("url") or "").strip() or torrent_url
            elif name == "link" and torrent_url is None:
                link = (child.text or "").strip()
                torrent_url = link or torrent_url
        items.append(FeedItem(
            title=title,
            infohash=_infohash(_text(element, "infoHash")),
            torrent_url=torrent_url or None,
            guid=_text(element, "guid"),
        ))
    return items


def fetch(url, timeout=30):
    request = Request(url, headers={"User-Agent": "Cardinal/0.1"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except (OSError, ValueError) as exc:
        raise FeedError("دریافت فید RSS ممکن نشد.") from exc


def fetch_items(url):
    return parse(fetch(url))
