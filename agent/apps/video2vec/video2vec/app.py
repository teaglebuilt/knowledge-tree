"""HTTP API, mirrored as MCP tools at /mcp (tool name = route operation_id)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse
from fastmcp import FastMCP
from starlette.concurrency import run_in_threadpool

from . import __version__, config, kb, note
from .sources import TranscriptBlocked, TranscriptUnavailable, VideoSource, registry, resolve

log = logging.getLogger("video2vec")

SOURCES = registry(config.LANGUAGES, config.METADATA)

VIDEO_URL = Query(None, description="Video URL; its source is detected from the URL")
VIDEO_ID = Query(None, description="Bare video id; used when url is unset")
SOURCE = Query(
    None,
    description=f"Source of a bare video_id ({', '.join(SOURCES)}); default {config.DEFAULT_SOURCE}",
)

api = FastAPI(title="video2vec", version=__version__)


async def _target(request: Request) -> tuple[VideoSource, str]:
    """(source, video_id) from query params, or a JSON body on POST."""
    params: dict = dict(request.query_params)
    if not (params.get("url") or params.get("video_id")) and request.method == "POST":
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if isinstance(body, dict):
            params = {**body, **params}
    ref = str(params.get("url") or params.get("video_id") or "")
    source = params.get("source") or None
    return resolve(SOURCES, ref, source, config.DEFAULT_SOURCE)


def _bad_request(exc: ValueError) -> JSONResponse:
    return JSONResponse({"error": "bad_request", "detail": str(exc)}, status_code=400)


def _blocked(source: VideoSource, video_id: str, exc: Exception) -> JSONResponse:
    # 502, never available=false: a block is transient and hits every video.
    log.warning("%s blocked transcript fetch for %s: %s", source.name, video_id, exc)
    return JSONResponse(
        {"error": "blocked", "source": source.name, "video_id": video_id, "detail": str(exc)},
        status_code=502,
    )


def _upstream(source: VideoSource, video_id: str, exc: Exception, error: str = "upstream_error"):
    log.exception("%s failed for %s:%s", error, source.name, video_id)
    return JSONResponse(
        {"error": error, "source": source.name, "video_id": video_id, "detail": str(exc)},
        status_code=502,
    )


def _unavailable(source: VideoSource, video_id: str, reason: str, detail: str) -> JSONResponse:
    # 200, not 404: Starlette already uses 404 for an unmatched route, so a 404
    # here would make a wrong URL look like a video without a transcript.
    return JSONResponse(
        {"source": source.name, "video_id": video_id, "available": False,
         "reason": reason, "detail": detail, "segments": []}
    )


async def _segments(source: VideoSource, video_id: str) -> list:
    """Segments; raises TranscriptUnavailable for none, TranscriptBlocked when blocked."""
    segments = await run_in_threadpool(source.fetch_segments, video_id)
    if not segments:
        raise TranscriptUnavailable("no_transcript", "transcript fetch returned no segments")
    return segments


@api.get("/transcript", operation_id="get_timed_transcript")
async def transcript(
    request: Request, url: str | None = VIDEO_URL, video_id: str | None = VIDEO_ID,
    source: str | None = SOURCE,
) -> JSONResponse:
    """Every transcript segment of a video as `{text, start, duration}`, plus metadata.

    `available: false` means the video has no transcript; do not invent one.
    """
    try:
        src, vid = await _target(request)
    except ValueError as exc:
        return _bad_request(exc)
    try:
        segments = await _segments(src, vid)
    except TranscriptUnavailable as exc:
        return _unavailable(src, vid, exc.reason, exc.detail)
    except TranscriptBlocked as exc:
        return _blocked(src, vid, exc)
    except Exception as exc:
        return _upstream(src, vid, exc)
    meta = await run_in_threadpool(src.fetch_metadata, vid)
    return JSONResponse(
        {"source": src.name, "video_id": vid, "available": True, "url": src.video_url(vid),
         "segments": segments, "captions_source": src.captions_source, **meta}
    )


@api.get("/video_info", operation_id="get_video_info")
async def video_info(
    request: Request, url: str | None = VIDEO_URL, video_id: str | None = VIDEO_ID,
    source: str | None = SOURCE,
) -> JSONResponse:
    """Title, channel, published date and duration for a video."""
    try:
        src, vid = await _target(request)
    except ValueError as exc:
        return _bad_request(exc)
    meta = await run_in_threadpool(src.fetch_metadata, vid)
    if not meta:
        return JSONResponse(
            {"error": "no_metadata", "source": src.name, "video_id": vid}, status_code=404
        )
    return JSONResponse({"source": src.name, "video_id": vid, "url": src.video_url(vid), **meta})


async def _note(src: VideoSource, vid: str) -> tuple[str, dict]:
    segments = await _segments(src, vid)
    meta = await run_in_threadpool(src.fetch_metadata, vid)
    markdown = note.render_markdown(src, vid, segments, meta, config.HEADING_INTERVAL)
    return markdown, {"segments": len(segments), **meta}


@api.get("/markdown", operation_id="get_transcript_markdown")
async def markdown(
    request: Request, url: str | None = VIDEO_URL, video_id: str | None = VIDEO_ID,
    source: str | None = SOURCE,
) -> JSONResponse:
    """The video's knowledge-tree note (not stored): every segment verbatim
    under `## h:mm:ss` headings, with frontmatter."""
    try:
        src, vid = await _target(request)
    except ValueError as exc:
        return _bad_request(exc)
    try:
        body, info = await _note(src, vid)
    except TranscriptUnavailable as exc:
        return _unavailable(src, vid, exc.reason, exc.detail)
    except TranscriptBlocked as exc:
        return _blocked(src, vid, exc)
    except Exception as exc:
        return _upstream(src, vid, exc)
    return JSONResponse(
        {"source": src.name, "video_id": vid, "available": True,
         "path": note.note_path(config.KB_PATH_PREFIX, src, vid), "markdown": body, **info}
    )


@api.post("/ingest", operation_id="ingest_video")
async def ingest(
    request: Request, url: str | None = VIDEO_URL, video_id: str | None = VIDEO_ID,
    source: str | None = SOURCE,
    force: bool = Query(False, description="Re-embed even if the stored transcript is unchanged"),
) -> JSONResponse:
    """Store a video's full transcript in the knowledge base (via kb-api).

    Writes <prefix>/<source>/<video_id>.md. An unchanged video returns
    `status: unchanged`. `available: false` means no transcript; nothing is stored.
    """
    try:
        src, vid = await _target(request)
    except ValueError as exc:
        return _bad_request(exc)
    try:
        body, info = await _note(src, vid)
    except TranscriptUnavailable as exc:
        return _unavailable(src, vid, exc.reason, exc.detail)
    except TranscriptBlocked as exc:
        return _blocked(src, vid, exc)
    except Exception as exc:
        return _upstream(src, vid, exc)

    path = note.note_path(config.KB_PATH_PREFIX, src, vid)
    try:
        receipt = await run_in_threadpool(
            kb.store_document, path, body, src.video_url(vid),
            info.get("title") or vid, note.tags(src), force,
        )
    except Exception as exc:
        return _upstream(src, vid, exc, error="ingest_error")
    return JSONResponse(
        {"source": src.name, "video_id": vid, "available": True,
         "title": info.get("title"), "segments": info["segments"], **receipt}
    )


@api.get("/healthz", include_in_schema=False)
async def healthz() -> JSONResponse:
    return JSONResponse(
        {"status": "ok", "service": "video2vec", "version": __version__,
         "sources": list(SOURCES), "languages": config.LANGUAGES}
    )


mcp = FastMCP.from_fastapi(
    api, name="video2vec", httpx_client_kwargs={"timeout": config.KB_API_TIMEOUT + 60}
)
mcp_app = mcp.http_app(path="/mcp")

app = FastAPI(
    title=api.title,
    version=api.version,
    routes=[*mcp_app.routes, *api.routes],
    lifespan=mcp_app.lifespan,
)
