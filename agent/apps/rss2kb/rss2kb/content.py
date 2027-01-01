"""An article's markdown: the feed body when it is complete, else the scraped page."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

from . import config

_BLANKS = re.compile(r"\n{3,}")
_VIDEO_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}
# Dropped with their contents; markdownify alone keeps a stripped tag's text.
_DROP = ("script", "style", "iframe", "noscript", "form")


class ScrapeFailed(Exception):
    """The page could not be fetched. `permanent` when retrying cannot help."""

    def __init__(self, detail: str, permanent: bool) -> None:
        super().__init__(detail)
        self.permanent = permanent


def is_video(url: str) -> bool:
    return urlparse(url).hostname in _VIDEO_HOSTS


def html_to_markdown(html: str) -> str:
    if not html.strip():
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_DROP):
        tag.decompose()
    md = MarkdownConverter(heading_style="ATX", bullets="-").convert_soup(soup)
    return _BLANKS.sub("\n\n", md).strip()


def scrape(url: str) -> str:
    """Main-content markdown from self-hosted Firecrawl (/v2/scrape)."""
    body = json.dumps({"url": url, "formats": ["markdown"], "onlyMainContent": True}).encode()
    req = urllib.request.Request(
        f"{config.FIRECRAWL_URL}/v2/scrape", data=body, method="POST",
        headers={"content-type": "application/json",
                 "authorization": f"Bearer {config.FIRECRAWL_API_KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=config.FIRECRAWL_TIMEOUT) as resp:
            data = json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:300]
        # Firecrawl relays the site's 4xx (gone, forbidden); 408/429/5xx are transient.
        permanent = 400 <= exc.code < 500 and exc.code not in (408, 429)
        raise ScrapeFailed(f"firecrawl {exc.code}: {detail}", permanent) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ScrapeFailed(f"firecrawl unreachable: {exc}", permanent=False) from exc
    page = data.get("data") or {}
    status = (page.get("metadata") or {}).get("statusCode") or 200
    if not data.get("success") or status >= 400:
        raise ScrapeFailed(
            f"{url} returned {status}: {data.get('error') or ''}".strip(),
            permanent=400 <= status < 500 and status not in (408, 429),
        )
    return _BLANKS.sub("\n\n", page.get("markdown") or "").strip()


def article_markdown(url: str, html: str, scraper=scrape) -> tuple[str, str]:
    """(markdown, content_source). Raises ScrapeFailed when there is nothing to store."""
    from_feed = html_to_markdown(html)
    if len(from_feed) >= config.MIN_FEED_CHARS or not url:
        return from_feed, "feed"
    try:
        scraped = scraper(url)
    except ScrapeFailed as exc:
        # A transient failure is retried next run rather than storing the
        # excerpt, which would mark the article done for good.
        if exc.permanent and from_feed:
            return from_feed, "feed"
        raise
    if len(scraped) <= len(from_feed):
        return from_feed, "feed"
    return scraped, "firecrawl"


def truncate(markdown: str, max_bytes: int) -> tuple[str, bool]:
    raw = markdown.encode()
    if len(raw) <= max_bytes:
        return markdown, False
    return raw[:max_bytes].decode(errors="ignore").rstrip() + "\n\n*[truncated]*", True
