"""Video sources. Add a platform by implementing VideoSource and registering it here."""

from __future__ import annotations

from .base import (
    Segment,
    TranscriptBlocked,
    TranscriptUnavailable,
    VideoMeta,
    VideoSource,
)
from .youtube import YouTube

__all__ = [
    "Segment",
    "TranscriptBlocked",
    "TranscriptUnavailable",
    "VideoMeta",
    "VideoSource",
    "registry",
    "resolve",
]


def registry(languages: list[str], metadata: bool) -> dict[str, VideoSource]:
    sources: list[VideoSource] = [YouTube(languages=languages, metadata=metadata)]
    return {s.name: s for s in sources}


def resolve(
    sources: dict[str, VideoSource], ref: str, source: str | None, default: str
) -> tuple[VideoSource, str]:
    """(source, video_id) for a URL or bare id.

    A URL picks its own source. A bare id belongs to `source` if given, else
    `default`, because ids are not unique across platforms.
    """
    ref = (ref or "").strip()
    if not ref:
        raise ValueError("url or video_id is required")
    if source is not None and source not in sources:
        raise ValueError(f"unknown source {source!r}; supported: {', '.join(sources)}")
    if "://" in ref:
        candidates = [sources[source]] if source else list(sources.values())
        for s in candidates:
            if video_id := s.parse_url(ref):
                return s, video_id
        raise ValueError(f"no supported source recognises {ref!r}")
    s = sources[source or default]
    if video_id := s.parse_id(ref):
        return s, video_id
    raise ValueError(f"{ref!r} is not a {s.name} video id")
