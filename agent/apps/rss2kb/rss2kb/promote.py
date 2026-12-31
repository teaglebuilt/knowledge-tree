"""One promote run: every promoted, unhandled article into the knowledge base.

State lives in FreshRSS labels, never here, so a run that dies half way loses
nothing: an article without `done`/`failed` is simply picked up again, and
kb-api answers `unchanged` for a note it already holds.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field

from . import config, content, note, sinks
from .freshrss import STARRED, Article

log = logging.getLogger("rss2kb")


@dataclass
class Source:
    """A stream that promotes its articles. `queue_label` is removed once handled.

    `newer_than` bounds both when an article was added to FreshRSS and when it
    was published: a newly imported feed's whole backlog counts as just added.
    """

    stream_id: str
    queue_label: str | None = None
    newer_than: int | None = None
    title_regex: re.Pattern | None = None


@dataclass
class Result:
    id: str
    title: str
    url: str
    status: str  # stored | unchanged | video | failed | retry | planned
    path: str | None = None
    chunks: int | None = None
    content_source: str | None = None
    error: str | None = None


@dataclass
class Report:
    results: list[Result] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for r in self.results:
            out[r.status] = out.get(r.status, 0) + 1
        return out


def sources(reader, now: float | None = None) -> list[Source]:
    now = now or time.time()
    out = [Source(reader.label_stream(label), queue_label=label) for label in config.PROMOTE_LABELS]
    if config.PROMOTE_STARRED:
        out.append(Source(STARRED))
    since = int(now - config.CATEGORY_MAX_AGE_HOURS * 3600)
    titles = re.compile(config.CATEGORY_TITLE_REGEX) if config.CATEGORY_TITLE_REGEX else None
    out += [Source(reader.label_stream(c), newer_than=since, title_regex=titles)
            for c in config.PROMOTE_CATEGORIES]
    return out


def pending(reader, srcs: list[Source], limit: int) -> list[tuple[Article, Source]]:
    """Unhandled articles, deduplicated across sources, oldest promotion first wins."""
    handled = {config.DONE_LABEL, config.FAILED_LABEL}
    seen: set[str] = set()
    out: list[tuple[Article, Source]] = []
    for src in srcs:
        for article in reader.stream(src.stream_id, src.newer_than):
            if len(out) >= limit:
                return out
            if article.id in seen or handled & set(article.labels):
                continue
            if src.newer_than and article.published < src.newer_than:
                continue
            if src.title_regex and not src.title_regex.search(article.title):
                continue
            seen.add(article.id)
            out.append((article, src))
    return out


def store(article: Article, scraper=content.scrape) -> Result:
    """Store one article. Raises StoreFailed/ScrapeFailed; the caller labels."""
    base = dict(id=article.short_id, title=article.title, url=article.url)
    if config.VIDEO2VEC_URL and content.is_video(article.url):
        resp = sinks.ingest_video(article.url)
        return Result(**base, status="video", path=resp.get("path"), chunks=resp.get("chunks"))
    body, source = content.article_markdown(article.url, article.html, scraper)
    if not body:
        raise sinks.StoreFailed("no content in the feed or on the page", permanent=True)
    path = note.note_path(config.KB_PATH_PREFIX, article)
    markdown = note.render_markdown(article, body, source)
    markdown, cut = content.truncate(markdown, config.MAX_MARKDOWN_BYTES)
    if cut:
        log.warning("truncated %s to %d bytes", path, config.MAX_MARKDOWN_BYTES)
    receipt = sinks.store_document(
        path, markdown, article.url, article.title or "Untitled",
        note.tags(article, set(config.PROMOTE_LABELS) | {config.DONE_LABEL, config.FAILED_LABEL}),
    )
    status = "unchanged" if receipt.get("status") == "unchanged" else "stored"
    return Result(**base, status=status, path=receipt.get("path", path),
                  chunks=receipt.get("chunks"), content_source=source)


def run(reader, dry_run: bool = False, limit: int | None = None, scraper=content.scrape) -> Report:
    report = Report()
    for article, src in pending(reader, sources(reader), limit or config.MAX_ITEMS):
        if dry_run:
            path = None if content.is_video(article.url) else note.note_path(config.KB_PATH_PREFIX, article)
            report.results.append(Result(article.short_id, article.title, article.url, "planned", path))
            continue
        try:
            result = store(article, scraper)
            outcome = config.DONE_LABEL
        except (sinks.StoreFailed, content.ScrapeFailed) as exc:
            if not exc.permanent:
                log.warning("retry later %s (%s): %s", article.short_id, article.url, exc)
                report.results.append(
                    Result(article.short_id, article.title, article.url, "retry", error=str(exc))
                )
                continue
            log.error("failed %s (%s): %s", article.short_id, article.url, exc)
            result = Result(article.short_id, article.title, article.url, "failed", error=str(exc))
            outcome = config.FAILED_LABEL
        reader.edit_labels([article.id], add=outcome, remove=src.queue_label)
        report.results.append(result)
    return report
