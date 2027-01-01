"""FreshRSS over its Google Reader API: read streams, add and remove labels."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field

LABEL = "user/-/label/"
STARRED = "user/-/state/com.google/starred"
PAGE = 100


@dataclass(frozen=True)
class Article:
    id: str  # long form, tag:google.com,2005:reader/item/<hex>
    title: str
    url: str
    feed: str
    feed_url: str
    category: str
    labels: tuple[str, ...]  # user labels, not folders
    published: int  # epoch seconds
    crawled_ms: int
    author: str
    html: str
    starred: bool = field(default=False)

    @property
    def short_id(self) -> str:
        """The decimal id freshrss-mcp and the web UI show."""
        return str(int(self.id.rsplit("/", 1)[-1], 16))


def parse_item(item: dict, folders: set[str]) -> Article:
    cats = item.get("categories", [])
    names = [c[len(LABEL):] for c in cats if c.startswith(LABEL)]
    links = item.get("canonical") or item.get("alternate") or [{}]
    body = (item.get("content") or item.get("summary") or {}).get("content", "")
    origin = item.get("origin", {})
    return Article(
        id=item["id"],
        title=(item.get("title") or "").strip(),
        url=links[0].get("href", ""),
        feed=origin.get("title", ""),
        feed_url=origin.get("htmlUrl", ""),
        category=next((n for n in names if n in folders), ""),
        labels=tuple(n for n in names if n not in folders),
        published=int(item.get("published") or 0),
        crawled_ms=int(item.get("crawlTimeMsec") or 0),
        author=item.get("author", ""),
        html=body,
        starred=STARRED in cats,
    )


class FreshRSS:
    def __init__(self, base_url: str, user: str, api_password: str, timeout: float = 60) -> None:
        self.api = f"{base_url}/api/greader.php"
        self.timeout = timeout
        self._auth: str | None = None
        self._auth = self._login(user, api_password)
        self._token: str | None = None
        self.folders = {
            t["id"][len(LABEL):]
            for t in self._get("/reader/api/0/tag/list", {"output": "json"}).get("tags", [])
            if t.get("type") == "folder"
        }

    def _request(self, path: str, data: dict | None = None, query: dict | None = None) -> bytes:
        url = f"{self.api}{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        body = urllib.parse.urlencode(data, doseq=True).encode() if data is not None else None
        headers = {"authorization": f"GoogleLogin auth={self._auth}"} if self._auth else {}
        req = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return resp.read()

    def _get(self, path: str, query: dict) -> dict:
        return json.loads(self._request(path, query=query) or b"{}")

    def _login(self, user: str, password: str) -> str:
        raw = self._request("/accounts/ClientLogin", {"Email": user, "Passwd": password}).decode()
        for line in raw.splitlines():
            if line.startswith("Auth="):
                return line[5:]
        raise RuntimeError("FreshRSS login returned no Auth token")

    def stream(self, stream_id: str, newer_than: int | None = None) -> Iterator[Article]:
        """Every item in a stream, newest first. `newer_than`: epoch seconds added."""
        query: dict = {"n": PAGE, "output": "json"}
        if newer_than:
            query["ot"] = newer_than
        path = "/reader/api/0/stream/contents/" + urllib.parse.quote(stream_id, safe="/-")
        while True:
            page = self._get(path, query)
            for item in page.get("items", []):
                yield parse_item(item, self.folders)
            if not page.get("continuation") or not page.get("items"):
                return
            query["c"] = page["continuation"]

    def label_stream(self, label: str) -> str:
        return LABEL + label

    def edit_labels(self, ids: list[str], add: str | None = None, remove: str | None = None) -> None:
        """One label added and/or one removed per call: FreshRSS reads a single
        `a` and `r`, but every repeated `i`."""
        if not ids or not (add or remove):
            return
        if self._token is None:
            self._token = self._request("/reader/api/0/token").decode().strip()
        data: dict = {"T": self._token, "i": ids}
        if add:
            data["a"] = LABEL + add
        if remove:
            data["r"] = LABEL + remove
        resp = self._request("/reader/api/0/edit-tag", data).decode().strip()
        if resp != "OK":
            raise RuntimeError(f"FreshRSS edit-tag answered {resp!r}")
