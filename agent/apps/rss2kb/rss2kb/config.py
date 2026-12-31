from __future__ import annotations

import os


def _list(name: str, default: str) -> list[str]:
    return [s.strip() for s in os.environ.get(name, default).split(",") if s.strip()]


def _bool(name: str, default: str) -> bool:
    return os.environ.get(name, default).lower() not in {"0", "false", "no", ""}


# FreshRSS Google Reader API (the same API password freshrss-mcp uses).
FRESHRSS_URL = os.environ.get("FRESHRSS_URL", "http://freshrss.feeds.svc.cluster.local").rstrip("/")
FRESHRSS_USER = os.environ.get("FRESHRSS_USER", "")
FRESHRSS_API_PASSWORD = os.environ.get("FRESHRSS_API_PASSWORD", "")

# What promotes an article. Labels are a queue: rss2kb removes them once the
# article is stored or has failed for good. Stars and categories are the
# user's, so they are never changed; `done`/`failed` keep them from repeating.
PROMOTE_LABELS = _list("RSS2KB_PROMOTE_LABELS", "kb")
PROMOTE_STARRED = _bool("RSS2KB_STARRED", "true")
PROMOTE_CATEGORIES = _list("RSS2KB_CATEGORIES", "")
# Categories only look this far back (by time added to FreshRSS), so adding a
# category does not backfill its whole history.
CATEGORY_MAX_AGE_HOURS = float(os.environ.get("RSS2KB_CATEGORY_MAX_AGE_HOURS", "72"))
DONE_LABEL = os.environ.get("RSS2KB_DONE_LABEL", "kb-done")
FAILED_LABEL = os.environ.get("RSS2KB_FAILED_LABEL", "kb-failed")
MAX_ITEMS = int(os.environ.get("RSS2KB_MAX_ITEMS", "40"))

# A feed body at least this long is used as is; a shorter one is an excerpt,
# so the page is scraped instead.
MIN_FEED_CHARS = int(os.environ.get("RSS2KB_MIN_FEED_CHARS", "1500"))
# kb-api caps request bodies at 2 MiB; a page past this is truncated.
MAX_MARKDOWN_BYTES = int(os.environ.get("RSS2KB_MAX_MARKDOWN_BYTES", str(512 * 1024)))

# Self-hosted Firecrawl, markdown only (no LLM formats, so no model cost).
FIRECRAWL_URL = os.environ.get(
    "FIRECRAWL_URL", "http://firecrawl-firecrawl-api.automation.svc.cluster.local:3002"
).rstrip("/")
FIRECRAWL_API_KEY = os.environ.get("FIRECRAWL_API_KEY", "fc-self-hosted")
FIRECRAWL_TIMEOUT = float(os.environ.get("FIRECRAWL_TIMEOUT_SECONDS", "90"))

# knowledge-tree kb-api (POST /v1/documents). PATH_PREFIX must sit inside
# kb-api's writePolicy.pathPrefixes.
KB_API_URL = os.environ.get("KB_API_URL", "http://kb-api.ai.svc.cluster.local:3000").rstrip("/")
KB_API_TOKEN = os.environ.get("KB_API_WRITE_TOKEN", "").strip()
KB_PATH_PREFIX = os.environ.get("KB_API_PATH_PREFIX", "tree/feeds/")
KB_API_TIMEOUT = float(os.environ.get("KB_API_TIMEOUT_SECONDS", "300"))

# video2vec POST /ingest for YouTube entries. Empty: videos are stored as
# articles (title and description only).
VIDEO2VEC_URL = os.environ.get("VIDEO2VEC_URL", "http://video2vec.ai.svc.cluster.local:3000").rstrip("/")
VIDEO2VEC_TIMEOUT = float(os.environ.get("VIDEO2VEC_TIMEOUT_SECONDS", "360"))

DIGEST_DAYS = int(os.environ.get("RSS2KB_DIGEST_DAYS", "7"))
