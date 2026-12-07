"""Write a note through kb-api, the only writer to the `knowledge` collection."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from . import config
from .note import SOURCE_TYPE


def store_document(
    path: str, markdown: str, source_url: str, title: str, tags: list[str], force: bool
) -> dict:
    # title and tags go as explicit fields: kb-api strips other frontmatter
    # before Qdrant, so these are the ones that stay filterable.
    body = json.dumps(
        {"path": path, "markdown": markdown, "source_type": SOURCE_TYPE,
         "source_url": source_url, "title": title, "tags": tags, "force": force}
    ).encode()
    headers = {"content-type": "application/json"}
    if config.KB_API_TOKEN:
        headers["authorization"] = f"Bearer {config.KB_API_TOKEN}"
    req = urllib.request.Request(
        f"{config.KB_API_URL}/v1/documents", data=body, headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=config.KB_API_TIMEOUT) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")[:500]
        raise RuntimeError(f"kb-api returned {exc.code}: {detail}") from exc
