from __future__ import annotations

import os


def _list(name: str, default: str) -> list[str]:
    return [s.strip() for s in os.environ.get(name, default).split(",") if s.strip()]


LANGUAGES = _list("VIDEO2VEC_LANGUAGES", "en")
METADATA = os.environ.get("VIDEO2VEC_METADATA", "true").lower() not in {"0", "false", "no"}
DEFAULT_SOURCE = os.environ.get("VIDEO2VEC_DEFAULT_SOURCE", "youtube")
# Seconds of video per `##` section; the knowledge chunker splits on headings.
HEADING_INTERVAL = max(30, int(os.environ.get("VIDEO2VEC_HEADING_INTERVAL_SECONDS", "240")))

# knowledge-tree kb-api (POST /v1/documents).
KB_API_URL = os.environ.get("KB_API_URL", "http://kb-api.ai.svc.cluster.local:3000").rstrip("/")
KB_API_TOKEN = os.environ.get("KB_API_WRITE_TOKEN", "").strip()
# Must sit inside kb-api's writePolicy.pathPrefixes. Notes land at
# <prefix><source>/<video_id>.md.
KB_PATH_PREFIX = os.environ.get("KB_API_PATH_PREFIX", "tree/video/")
KB_API_TIMEOUT = float(os.environ.get("KB_API_TIMEOUT_SECONDS", "300"))
