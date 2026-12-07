import pytest

from video2vec import note
from video2vec.sources import registry, resolve
from video2vec.sources.youtube import YouTube

SOURCES = registry(["en"], metadata=False)
VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "ref",
    [
        f"https://www.youtube.com/watch?v={VID}",
        f"https://www.youtube.com/watch?feature=share&v={VID}",
        f"https://youtu.be/{VID}?t=10",
        f"https://m.youtube.com/watch?v={VID}",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://www.youtube.com/embed/{VID}",
        f"https://www.youtube.com/live/{VID}",
        VID,
    ],
)
def test_resolve_youtube(ref):
    src, vid = resolve(SOURCES, ref, None, "youtube")
    assert (src.name, vid) == ("youtube", VID)


@pytest.mark.parametrize(
    "ref, source",
    [
        ("", None),
        ("not-an-id", None),
        (f"https://vimeo.com/{VID}", None),
        (f"https://evil.example/watch?v={VID}", None),
        (VID, "vimeo"),
    ],
)
def test_resolve_rejects(ref, source):
    with pytest.raises(ValueError):
        resolve(SOURCES, ref, source, "youtube")


def test_render_markdown_buckets_and_deep_links():
    segments = [
        {"text": "hello", "start": 0.0, "duration": 1.0},
        {"text": "  world \n", "start": 100.0, "duration": 1.0},
        {"text": "", "start": 200.0, "duration": 1.0},
        {"text": "later", "start": 250.0, "duration": 1.0},
    ]
    meta = {"title": "A talk", "channel": "chan", "published_at": "2026-01-02"}
    md = note.render_markdown(YouTube(), VID, segments, meta, heading_interval=240)

    assert md.startswith("---\ntitle: \"A talk\"\n")
    assert 'source_type: "video"' in md
    assert 'video_source: "youtube"' in md
    assert "## 0:00:00\n" in md and "hello world" in md
    assert f"(https://www.youtube.com/watch?v={VID}&t=240s)" in md
    assert "## 0:04:00\n" in md and "later" in md
    assert "duration_seconds" not in md  # None values are omitted
    assert md == note.render_markdown(YouTube(), VID, segments, meta, heading_interval=240)


def test_note_path():
    assert note.note_path("tree/video/", YouTube(), VID) == f"tree/video/youtube/{VID}.md"
