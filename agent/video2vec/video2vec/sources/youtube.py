"""YouTube: captions via youtube-transcript-api, metadata via yt-dlp."""

from __future__ import annotations

import logging
import os
import re

from .base import Segment, TranscriptBlocked, TranscriptUnavailable, VideoMeta

log = logging.getLogger(__name__)

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_URL_RE = re.compile(
    r"^https?://(?:(?:www|m|music)\.)?(?:youtube\.com|youtube-nocookie\.com|youtu\.be)/"
)
_URL_ID_RE = re.compile(r"(?:[?&]v=|/shorts/|/embed/|/live/|youtu\.be/)([A-Za-z0-9_-]{11})")


def _iso_date(upload_date: str | None) -> str | None:
    if upload_date and re.fullmatch(r"\d{8}", upload_date):
        return f"{upload_date[:4]}-{upload_date[4:6]}-{upload_date[6:]}"
    return None


class YouTube:
    name = "youtube"
    # youtube-transcript-api does not surface manual vs auto-generated, and
    # guessing would be worse than admitting it.
    captions_source = "unknown"

    def __init__(self, languages: list[str] | None = None, metadata: bool = True) -> None:
        self.languages = languages or ["en"]
        self.metadata = metadata

    def parse_url(self, url: str) -> str | None:
        if not _URL_RE.match(url.strip()):
            return None
        m = _URL_ID_RE.search(url)
        return m.group(1) if m else None

    def parse_id(self, value: str) -> str | None:
        value = value.strip()
        return value if _ID_RE.match(value) else None

    def video_url(self, video_id: str, at: int | None = None) -> str:
        url = f"https://www.youtube.com/watch?v={video_id}"
        return f"{url}&t={at}s" if at is not None else url

    def _proxy_config(self):
        """Webshare or generic proxy: YouTube blocks datacenter IPs."""
        user = os.environ.get("WEBSHARE_PROXY_USERNAME")
        password = os.environ.get("WEBSHARE_PROXY_PASSWORD")
        if user and password:
            from youtube_transcript_api.proxies import WebshareProxyConfig

            return WebshareProxyConfig(proxy_username=user, proxy_password=password)
        http_url = os.environ.get("YT_HTTP_PROXY")
        https_url = os.environ.get("YT_HTTPS_PROXY")
        if http_url or https_url:
            from youtube_transcript_api.proxies import GenericProxyConfig

            return GenericProxyConfig(http_url=http_url, https_url=https_url)
        return None

    def fetch_segments(self, video_id: str) -> list[Segment]:
        from youtube_transcript_api import YouTubeTranscriptApi
        from youtube_transcript_api._errors import CouldNotRetrieveTranscript, RequestBlocked

        proxy = self._proxy_config()
        api = YouTubeTranscriptApi(proxy_config=proxy) if proxy else YouTubeTranscriptApi()
        try:
            fetched = api.fetch(video_id, languages=self.languages)
        except RequestBlocked as exc:
            raise TranscriptBlocked(str(exc)) from exc
        except CouldNotRetrieveTranscript as exc:
            raise TranscriptUnavailable("no_transcript", str(exc)) from exc
        return [
            {"text": s.text, "start": float(s.start), "duration": float(s.duration)}
            for s in fetched.snippets
        ]

    def fetch_metadata(self, video_id: str) -> VideoMeta:
        if not self.metadata:
            return {}
        try:
            import yt_dlp

            opts = {"quiet": True, "skip_download": True, "no_warnings": True}
            if proxy := (os.environ.get("YT_HTTPS_PROXY") or os.environ.get("YT_HTTP_PROXY")):
                opts["proxy"] = proxy
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(self.video_url(video_id), download=False)
        except Exception as exc:  # metadata is best-effort; captions still usable
            log.warning("metadata lookup failed for %s: %s", video_id, exc)
            return {}
        return {
            "title": info.get("title"),
            "channel": info.get("uploader") or info.get("channel"),
            "channel_id": info.get("channel_id"),
            "published_at": _iso_date(info.get("upload_date")),
            "duration_seconds": info.get("duration"),
        }
