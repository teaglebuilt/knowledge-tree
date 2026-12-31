import re
import time
from datetime import datetime, timezone

import pytest

from rss2kb import config, content, digest, note, promote, sinks
from rss2kb.freshrss import LABEL, STARRED, Article, parse_item

# kb-api's slug rule for write paths (kb/services/write_policy.py).
KB_PATH = re.compile(r"^[a-z0-9._/-]+\.md$")
FOLDERS = {"GitHub Releases", "Homelab"}

# Shape of a live FreshRSS GReader item.
ITEM = {
    "id": "tag:google.com,2005:reader/item/00066361e7718648",
    "crawlTimeMsec": "1798122006218",
    "published": 1798121093,
    "title": "FreshRSS 1.31.1",
    "canonical": [{"href": "https://github.com/FreshRSS/FreshRSS/releases/tag/1.31.1"}],
    "categories": [
        "user/-/state/com.google/reading-list",
        "user/-/label/GitHub Releases",
        "user/-/label/kb",
        "user/-/state/org.freshrss/main",
    ],
    "origin": {"streamId": "feed/1", "htmlUrl": "https://github.com/FreshRSS/FreshRSS/",
               "title": "FreshRSS releases"},
    "summary": {"content": "<p>Security <b>release</b>.</p>"},
    "author": "Alkarex",
}


def article(**kw) -> Article:
    base = parse_item(ITEM, FOLDERS)
    return Article(**{**base.__dict__, **kw})


def test_parse_item_splits_folder_from_labels():
    a = parse_item(ITEM, FOLDERS)
    assert a.category == "GitHub Releases"
    assert a.labels == ("kb",)
    assert a.short_id == "1798122006218312"
    assert a.url.endswith("/1.31.1")
    assert a.html == "<p>Security <b>release</b>.</p>"
    assert not a.starred


def test_parse_item_starred():
    a = parse_item({**ITEM, "categories": ITEM["categories"] + [STARRED]}, FOLDERS)
    assert a.starred


@pytest.mark.parametrize("text, want", [
    ("Kubernetes v1.33: Octarine", "kubernetes-v1-33-octarine"),
    ("Ça marche — très bien!", "ca-marche-tres-bien"),
    ("", "untitled"),
    ("???", "untitled"),
])
def test_slug(text, want):
    assert note.slug(text) == want


def test_note_path_is_stable_and_allowed_by_kb_api():
    a = article(title="Weird: Title / With Slashes?!")
    p = note.note_path("tree/feeds/", a)
    assert p == note.note_path("tree/feeds", a)
    assert p.startswith("tree/feeds/github-releases/freshrss-releases/weird-title-with-slashes-")
    assert KB_PATH.match(p)
    assert note.note_path("tree/feeds/", article(url="https://other.example/x")) != p


def test_render_markdown_is_deterministic_and_quotes_frontmatter():
    a = article(title='He said: "ship it"')
    md = note.render_markdown(a, "Body text", "feed")
    assert md == note.render_markdown(a, "Body text", "feed")
    assert 'title: "He said: \\"ship it\\""' in md
    assert 'freshrss_id: "1798122006218312"' in md
    assert "# He said: \"ship it\"" in md
    assert md.rstrip().endswith("Body text")


def test_tags_drop_control_labels():
    a = article(labels=("kb", "kb-done", "Reading List"))
    assert note.tags(a, {"kb", "kb-done"}) == ["feed", "github-releases", "freshrss-releases", "reading-list"]


def test_html_to_markdown():
    md = content.html_to_markdown("<h2>Hi</h2><script>x()</script><ul><li>a</li></ul><p></p><p></p>")
    assert md == "## Hi\n\n- a"


def test_full_feed_body_skips_scrape(monkeypatch):
    monkeypatch.setattr(config, "MIN_FEED_CHARS", 10)
    body, src = content.article_markdown("https://x.example", "<p>" + "word " * 10 + "</p>",
                                         scraper=lambda url: pytest.fail("scraped"))
    assert src == "feed" and body.startswith("word")


def test_excerpt_is_scraped(monkeypatch):
    monkeypatch.setattr(config, "MIN_FEED_CHARS", 1000)
    body, src = content.article_markdown("https://x.example", "<p>short</p>",
                                         scraper=lambda url: "# Full page\n\nlots of text")
    assert (body, src) == ("# Full page\n\nlots of text", "firecrawl")


def test_transient_scrape_failure_is_retried_not_stored(monkeypatch):
    monkeypatch.setattr(config, "MIN_FEED_CHARS", 1000)

    def down(url):
        raise content.ScrapeFailed("timeout", permanent=False)

    with pytest.raises(content.ScrapeFailed):
        content.article_markdown("https://x.example", "<p>short</p>", scraper=down)


def test_permanent_scrape_failure_falls_back_to_excerpt(monkeypatch):
    monkeypatch.setattr(config, "MIN_FEED_CHARS", 1000)

    def gone(url):
        raise content.ScrapeFailed("404", permanent=True)

    assert content.article_markdown("https://x.example", "<p>short</p>", scraper=gone) == ("short", "feed")


def test_truncate():
    assert content.truncate("abc", 10) == ("abc", False)
    cut, was_cut = content.truncate("é" * 10, 5)
    assert was_cut and cut.startswith("éé") and cut.endswith("*[truncated]*")


@pytest.mark.parametrize("url, video", [
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", True),
    ("https://youtu.be/dQw4w9WgXcQ", True),
    ("https://evil.example/youtube.com/watch", False),
])
def test_is_video(url, video):
    assert content.is_video(url) is video


class FakeReader:
    def __init__(self, streams: dict[str, list[Article]]):
        self.streams = streams
        self.edits: list[tuple[list[str], str | None, str | None]] = []

    def label_stream(self, label):
        return LABEL + label

    def stream(self, stream_id, newer_than=None):
        yield from self.streams.get(stream_id, [])

    def edit_labels(self, ids, add=None, remove=None):
        self.edits.append((ids, add, remove))


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(config, "PROMOTE_LABELS", ["kb"])
    monkeypatch.setattr(config, "PROMOTE_STARRED", True)
    monkeypatch.setattr(config, "PROMOTE_CATEGORIES", ["GitHub Releases"])
    monkeypatch.setattr(config, "MIN_FEED_CHARS", 1)
    monkeypatch.setattr(config, "VIDEO2VEC_URL", "http://video2vec")
    stored = []

    def store_document(path, markdown, source_url, title, tags):
        stored.append(path)
        return {"path": path, "status": "ingested", "chunks": 3}

    monkeypatch.setattr(sinks, "store_document", store_document)
    return stored


def test_promote_label_queue_is_consumed(cfg):
    a = article()
    reader = FakeReader({LABEL + "kb": [a]})
    report = promote.run(reader)
    assert report.counts() == {"stored": 1}
    assert reader.edits == [([a.id], "kb-done", "kb")]
    assert cfg == [note.note_path(config.KB_PATH_PREFIX, a)]


def test_starred_and_category_keep_their_state_and_dedupe(cfg):
    a = article(published=int(time.time()))
    b = article(id="tag:google.com,2005:reader/item/0000000000000002", url="https://b.example",
                published=int(time.time()))
    reader = FakeReader({STARRED: [a], LABEL + "GitHub Releases": [a, b]})
    promote.run(reader)
    assert reader.edits == [([a.id], "kb-done", None), ([b.id], "kb-done", None)]


def test_category_skips_old_backlog(cfg):
    old = article(published=1_000)
    reader = FakeReader({LABEL + "GitHub Releases": [old]})
    assert promote.run(reader).results == []
    # The same article queued by hand is stored whatever its age.
    reader = FakeReader({LABEL + "kb": [old]})
    assert promote.run(reader).counts() == {"stored": 1}


@pytest.mark.parametrize("title, kept", [
    ("13.4.1", True), ("n8n@3.7.9", True), ("v1.19.2", True), ("FreshRSS 1.31.1", True),
    ("stable", False), ("v2", False), ("v0.41.0-rc1", False), ("2027.1.0b0", False),
])
def test_category_title_filter(cfg, title, kept):
    a = article(title=title, published=int(time.time()))
    reader = FakeReader({LABEL + "GitHub Releases": [a]})
    assert len(promote.run(reader).results) == int(kept)


def test_handled_articles_are_skipped(cfg):
    reader = FakeReader({LABEL + "kb": [article(labels=("kb", "kb-done")), article(labels=("kb-failed",))]})
    assert promote.run(reader).results == []


def test_permanent_failure_is_labelled(cfg, monkeypatch):
    def reject(*a, **k):
        raise sinks.StoreFailed("403 policy", permanent=True)

    monkeypatch.setattr(sinks, "store_document", reject)
    a = article()
    reader = FakeReader({LABEL + "kb": [a]})
    report = promote.run(reader)
    assert report.counts() == {"failed": 1}
    assert reader.edits == [([a.id], "kb-failed", "kb")]


def test_transient_failure_leaves_the_article_queued(cfg, monkeypatch):
    def down(*a, **k):
        raise sinks.StoreFailed("503", permanent=False)

    monkeypatch.setattr(sinks, "store_document", down)
    reader = FakeReader({LABEL + "kb": [article()]})
    assert promote.run(reader).counts() == {"retry": 1}
    assert reader.edits == []


def test_video_goes_to_video2vec(cfg, monkeypatch):
    monkeypatch.setattr(sinks, "ingest_video",
                        lambda url: {"path": "tree/video/youtube/abc.md", "chunks": 9, "status": "ingested"})
    a = article(url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    reader = FakeReader({LABEL + "kb": [a]})
    report = promote.run(reader)
    assert [r.status for r in report.results] == ["video"]
    assert cfg == []
    assert reader.edits == [([a.id], "kb-done", "kb")]


def test_dry_run_writes_nothing(cfg):
    reader = FakeReader({LABEL + "kb": [article()]})
    assert promote.run(reader, dry_run=True).counts() == {"planned": 1}
    assert reader.edits == [] and cfg == []


def test_limit(cfg):
    items = [article(id=f"tag:google.com,2005:reader/item/{i:016x}", url=f"https://x/{i}") for i in range(5)]
    reader = FakeReader({LABEL + "kb": items})
    assert len(promote.run(reader, limit=2).results) == 2


def test_digest_render_groups_by_category():
    end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    md = digest.render([article(), article(category="", url="https://y")], end, end)
    assert digest.digest_path("tree/feeds/", end) == "tree/feeds/_digest/2026-w53.md"
    assert KB_PATH.match(digest.digest_path("tree/feeds/", end))
    assert "# Feed digest 2026-W53" in md
    assert "## GitHub Releases" in md and "## Uncategorized" in md
    assert "[FreshRSS 1.31.1](https://github.com/FreshRSS/FreshRSS/releases/tag/1.31.1)" in md
