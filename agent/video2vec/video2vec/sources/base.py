"""The contract every video source implements."""

from __future__ import annotations

from typing import Protocol, TypedDict


class Segment(TypedDict):
    text: str
    start: float
    duration: float


class VideoMeta(TypedDict, total=False):
    title: str | None
    channel: str | None
    channel_id: str | None
    published_at: str | None  # YYYY-MM-DD
    duration_seconds: int | None


class TranscriptUnavailable(Exception):
    """The video has no transcript. Permanent: retrying will not help."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason
        self.detail = detail


class TranscriptBlocked(Exception):
    """The source rate-limited or IP-blocked us. Transient, and never a
    TranscriptUnavailable: a caller who conflates the two records a block as
    a permanent fact about the video and stops retrying."""


class VideoSource(Protocol):
    #: Lowercase id: the `source` request field and the note path segment.
    name: str
    #: Where captions came from, when the source cannot tell ("unknown").
    captions_source: str

    def parse_url(self, url: str) -> str | None:
        """The video id if `url` belongs to this source, else None."""

    def parse_id(self, value: str) -> str | None:
        """`value` if it is a well-formed bare id for this source, else None."""

    def video_url(self, video_id: str, at: int | None = None) -> str:
        """Canonical watch URL, optionally deep-linked to second `at`."""

    def fetch_segments(self, video_id: str) -> list[Segment]:
        """Every transcript segment. Raises TranscriptUnavailable/TranscriptBlocked."""

    def fetch_metadata(self, video_id: str) -> VideoMeta:
        """Best-effort metadata; {} on failure, never raises."""
