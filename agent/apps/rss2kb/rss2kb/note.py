"""Render an article as a knowledge-tree note. No LLM: the body is stored as fetched."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timezone

from .freshrss import Article

SOURCE_TYPE = "feed"
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slug(text: str, max_len: int = 60) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    s = _NON_SLUG.sub("-", ascii_text.lower()).strip("-")
    return s[:max_len].rstrip("-") or "untitled"


def note_path(prefix: str, article: Article) -> str:
    """Stable per article URL, so a re-run replaces the note instead of duplicating it."""
    key = hashlib.sha1((article.url or article.id).encode()).hexdigest()[:8]
    return (
        f"{prefix.rstrip('/')}/{slug(article.category or 'uncategorized', 40)}/"
        f"{slug(article.feed or 'unknown', 40)}/{slug(article.title, 72)}-{key}.md"
    )


def tags(article: Article, control_labels: set[str]) -> list[str]:
    extra = [slug(label, 40) for label in article.labels if label not in control_labels]
    base = ["feed", slug(article.category or "uncategorized", 40), slug(article.feed or "unknown", 40)]
    return list(dict.fromkeys(base + extra))


def iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if epoch else ""


def render_markdown(article: Article, body: str, content_source: str) -> str:
    # JSON strings are valid YAML scalars, so titles with colons or quotes are safe.
    front = {
        "title": article.title or "Untitled",
        "source_url": article.url,
        "source_type": SOURCE_TYPE,
        "feed": article.feed,
        "feed_url": article.feed_url,
        "category": article.category,
        "author": article.author,
        "published_at": iso(article.published),
        "freshrss_id": article.short_id,
        "content_source": content_source,
    }
    lines = ["---", *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in front.items() if v), "---", ""]
    byline = " · ".join(
        p for p in (article.feed, article.author, iso(article.published)[:10],
                    f"[original]({article.url})" if article.url else "") if p
    )
    lines += [f"# {front['title']}", "", f"> {byline}", "", body.strip(), ""]
    return "\n".join(lines)
