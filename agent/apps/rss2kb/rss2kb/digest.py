"""Weekly digest: one note listing what rss2kb stored, grouped by category."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from . import config, content, note, sinks


def digest_path(prefix: str, when: datetime) -> str:
    year, week, _ = when.isocalendar()
    return f"{prefix.rstrip('/')}/_digest/{year}-w{week:02d}.md"


def title(when: datetime) -> str:
    year, week, _ = when.isocalendar()
    return f"Feed digest {year}-W{week:02d}"


def render(articles: list, start: datetime, end: datetime) -> str:
    by_category: dict[str, list] = {}
    for a in articles:
        by_category.setdefault(a.category or "Uncategorized", []).append(a)
    lines = [
        "---",
        f'title: "{title(end)}"',
        "source_type: feed",
        "---",
        "",
        f"# {title(end)}",
        "",
        f"{len(articles)} articles stored from FreshRSS between "
        f"{start:%Y-%m-%d} and {end:%Y-%m-%d}.",
    ]
    for category in sorted(by_category):
        lines += ["", f"## {category}", ""]
        for a in sorted(by_category[category], key=lambda x: x.published, reverse=True):
            where = "video" if content.is_video(a.url) else f"`{note.note_path(config.KB_PATH_PREFIX, a)}`"
            lines.append(f"- [{a.title or 'Untitled'}]({a.url}) — {a.feed} · "
                         f"{note.iso(a.published)[:10]} · {where}")
    return "\n".join(lines) + "\n"


def run(reader, days: int | None = None, dry_run: bool = False, now: float | None = None) -> dict:
    days = days or config.DIGEST_DAYS
    now = now or time.time()
    since = int(now - days * 86400)
    articles = list(reader.stream(reader.label_stream(config.DONE_LABEL), newer_than=since))
    end = datetime.fromtimestamp(now, tz=timezone.utc)
    start = datetime.fromtimestamp(since, tz=timezone.utc)
    path = digest_path(config.KB_PATH_PREFIX, end)
    markdown = render(articles, start, end)
    if dry_run or not articles:
        return {"path": path, "articles": len(articles), "status": "planned" if articles else "empty",
                "markdown": markdown if dry_run else None}
    receipt = sinks.store_document(path, markdown, "", title(end), ["feed", "digest"])
    return {"path": path, "articles": len(articles), "status": receipt.get("status"),
            "chunks": receipt.get("chunks")}
