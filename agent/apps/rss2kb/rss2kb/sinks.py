"""Where articles go: kb-api for articles, video2vec for videos. Both via HTTP."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import config


class StoreFailed(Exception):
    """A write did not land. `permanent` when retrying the same request cannot help."""

    def __init__(self, detail: str, permanent: bool) -> None:
        super().__init__(detail)
        self.permanent = permanent


def _post(url: str, payload: dict, timeout: float, headers: dict | None = None) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"content-type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        # 4xx is the request itself (policy, size, schema); 408/429/5xx are transient.
        permanent = 400 <= exc.code < 500 and exc.code not in (408, 429)
        raise StoreFailed(f"{url} returned {exc.code}: {detail}", permanent) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise StoreFailed(f"{url} unreachable: {exc}", permanent=False) from exc


def store_document(path: str, markdown: str, source_url: str, title: str, tags: list[str]) -> dict:
    # title and tags go as explicit fields: kb-api strips other frontmatter
    # before Qdrant, so these are the ones that stay filterable.
    headers = {"authorization": f"Bearer {config.KB_API_TOKEN}"} if config.KB_API_TOKEN else {}
    receipt = _post(
        f"{config.KB_API_URL}/v1/documents",
        {"path": path, "markdown": markdown, "source_type": "feed",
         "source_url": source_url or None, "title": title, "tags": tags},
        config.KB_API_TIMEOUT, headers,
    )
    if receipt.get("status") == "empty":
        raise StoreFailed(f"kb-api stored no chunks for {path}", permanent=True)
    return receipt


def ingest_video(url: str) -> dict:
    """video2vec stores the transcript itself, under tree/video/<source>/."""
    resp = _post(f"{config.VIDEO2VEC_URL}/ingest", {"url": url}, config.VIDEO2VEC_TIMEOUT)
    if resp.get("available") is False:
        raise StoreFailed(f"no transcript: {resp.get('reason')}", permanent=True)
    return resp
