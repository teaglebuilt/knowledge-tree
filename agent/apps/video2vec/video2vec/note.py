"""Render a transcript as a knowledge-tree note. No LLM: every segment, verbatim."""

from __future__ import annotations

import json

from .sources import Segment, VideoMeta, VideoSource

SOURCE_TYPE = "video"


def _timestamp(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def note_path(prefix: str, source: VideoSource, video_id: str) -> str:
    return f"{prefix.rstrip('/')}/{source.name}/{video_id}.md"


def tags(source: VideoSource) -> list[str]:
    return ["video", source.name]


def render_markdown(
    source: VideoSource,
    video_id: str,
    segments: list[Segment],
    meta: VideoMeta,
    heading_interval: int,
) -> str:
    """Segments under a `## h:mm:ss` heading per interval, each with a deep link.

    The knowledge chunker splits on headings, so each chunk stays citeable to
    a point in the video. Deterministic for a given transcript, so a re-ingest
    is `unchanged` rather than a re-embed.
    """
    front = {
        "title": meta.get("title") or video_id,
        "tags": tags(source),
        "source_type": SOURCE_TYPE,
        "source_url": source.video_url(video_id),
        "video_source": source.name,
        "video_id": video_id,
        "channel": meta.get("channel"),
        "published_at": meta.get("published_at"),
        "duration_seconds": meta.get("duration_seconds"),
        "captions_source": source.captions_source,
    }
    lines = ["---"]
    lines += [f"{k}: {json.dumps(v)}" for k, v in front.items() if v is not None]
    lines += ["---", ""]

    section_start: int | None = None
    buffer: list[str] = []

    def flush() -> None:
        if section_start is None or not buffer:
            return
        stamp = _timestamp(section_start)
        lines.extend(
            [f"## {stamp}", f"[{stamp}]({source.video_url(video_id, section_start)})", "",
             " ".join(buffer), ""]
        )

    for seg in segments:
        text = " ".join(str(seg.get("text") or "").split())
        if not text:
            continue
        bucket = int(seg.get("start") or 0) // heading_interval * heading_interval
        if bucket != section_start:
            flush()
            section_start, buffer = bucket, []
        buffer.append(text)
    flush()
    return "\n".join(lines).rstrip() + "\n"
