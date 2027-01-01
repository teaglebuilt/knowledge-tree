# rss2kb

Stores promoted FreshRSS articles in the knowledge base's `knowledge`
collection. FreshRSS is the inbox (every feed in homelab
`platform/feed/feeds.yaml`, polled every 20 minutes); the knowledge base is the
library. An article moves from one to the other only when something promotes
it. Like video2vec, rss2kb writes through **kb-api**, and no LLM touches the
content.

## What promotes an article

| Source | Set by | After storing |
|---|---|---|
| Label `kb` | you, or feed-agent triage | `kb` swapped for `kb-done` |
| Star | you | `kb-done` added, star kept |
| Folder in `RSS2KB_CATEGORIES` (GitHub Releases) | nobody: automatic | `kb-done` added |

Folders only take articles published and added in the last
`RSS2KB_CATEGORY_MAX_AGE_HOURS` (72h), whose title ends in a final version
(`RSS2KB_CATEGORY_TITLE_REGEX`). That drops a newly imported feed's backlog,
moving tags (`stable`, `v2`) and pre-releases (`-rc1`, `b0`).

All state lives in FreshRSS labels. A run that dies half way loses nothing:
an article without `kb-done` or `kb-failed` is picked up again, and kb-api
answers `unchanged` for a note it already holds.

## Per article

```
YouTube URL ──▶ video2vec POST /ingest (tree/video/youtube/<id>.md)
otherwise   ──▶ feed body ≥ RSS2KB_MIN_FEED_CHARS ? feed body : Firecrawl /v2/scrape markdown
            ──▶ note: frontmatter + "# title" + byline + body
            ──▶ kb-api POST /v1/documents  source_type: feed
                tree/feeds/<category>/<feed>/<title-slug>-<sha1(url)[:8]>.md
```

| Outcome | Label | Examples |
|---|---|---|
| stored / unchanged / video | `kb-done` | |
| permanent failure | `kb-failed` | page 404, kb-api 4xx (policy, size), no transcript, no content |
| transient failure | none, retried next run | Firecrawl or kb-api down, 429, 5xx, video2vec blocked |

A permanent scrape failure falls back to the feed excerpt when there is one; a
transient one never does, so an excerpt is not stored in place of a page that
was only briefly unreachable. Notes over `RSS2KB_MAX_MARKDOWN_BYTES` (512 KiB)
are truncated.

Find what failed: `kb-failed` label in FreshRSS, or the CronJob log. Retry: swap
`kb-failed` for `kb` (feed-agent `manage_feed` skill).

## Commands

```bash
python -m rss2kb promote [--limit N] [--dry-run]   # one run; JSON report on stdout
python -m rss2kb digest  [--days 7]  [--dry-run]   # tree/feeds/_digest/<year>-w<week>.md
```

`promote` exits 1 only when every article it tried hit a transient failure
(the services it needs are down); permanent failures are labelled and reported.

The digest lists articles labelled `kb-done` that were added to FreshRSS in
the window, grouped by folder, with each note's path.

## Configuration

| Env | Default | |
|---|---|---|
| `FRESHRSS_URL` / `FRESHRSS_USER` / `FRESHRSS_API_PASSWORD` | in-cluster / – / – | Google Reader API, same password as freshrss-mcp |
| `RSS2KB_PROMOTE_LABELS` | `kb` | comma-separated queue labels |
| `RSS2KB_STARRED` | `true` | |
| `RSS2KB_CATEGORIES` | empty | comma-separated folders |
| `RSS2KB_CATEGORY_MAX_AGE_HOURS` | `72` | |
| `RSS2KB_CATEGORY_TITLE_REGEX` | `\d+(\.\d+)+$` | empty: any title |
| `RSS2KB_DONE_LABEL` / `RSS2KB_FAILED_LABEL` | `kb-done` / `kb-failed` | |
| `RSS2KB_MAX_ITEMS` | `40` | per run |
| `RSS2KB_MIN_FEED_CHARS` | `1500` | |
| `FIRECRAWL_URL` / `FIRECRAWL_API_KEY` | in-cluster / `fc-self-hosted` | |
| `KB_API_URL` / `KB_API_WRITE_TOKEN` / `KB_API_PATH_PREFIX` | in-cluster / – / `tree/feeds/` | prefix must be in kb-api `writePolicy.pathPrefixes` |
| `VIDEO2VEC_URL` | in-cluster | empty: videos stored as articles |

## Develop

```bash
make rss2kb-test     # unit tests
make rss2kb-build    # local image
make rss2kb-push     # amd64 image to GHCR
```

Deployed by the knowledge-agent chart (`rss2kb.enabled`) on the application
cluster, as two CronJobs: `rss2kb-promote` every 30 minutes and `rss2kb-digest`
on Sunday nights.
