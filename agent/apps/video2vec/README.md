# video2vec

Stores a video's full transcript in the knowledge base's `knowledge` collection.
It is to videos what doc2vec is to vendor documentation, except that it writes
through **kb-api** instead of to Qdrant directly. kb-api stays the only writer.

Each video platform is a **source**. YouTube is the only one today.

| Route | MCP tool | Returns |
|---|---|---|
| `GET /transcript` | `get_timed_transcript` | every segment `{text,start,duration}` plus metadata |
| `GET /video_info` | `get_video_info` | title, channel, published date, duration |
| `GET /markdown` | `get_transcript_markdown` | the note, not stored |
| `POST /ingest` | `ingest_video` | stores the note through kb-api `POST /v1/documents`, returns its receipt |
| `GET /healthz` | (none) | liveness, sources, languages |

Every route takes `url`, or `video_id` plus an optional `source`. As query
parameters on any route, or a JSON body on `POST /ingest`. A URL picks its own
source. A bare id belongs to `source`, else `VIDEO2VEC_DEFAULT_SOURCE`, because
ids are not unique across platforms.

The MCP tools at `/mcp` (streamable HTTP) are generated from these routes by
`FastMCP.from_fastapi`, so the HTTP contract and the tools cannot drift.

## The note

Built in code from every segment, with no LLM in the write path, so nothing is
dropped or paraphrased. Segments sit verbatim under a `## h:mm:ss` heading every
`VIDEO2VEC_HEADING_INTERVAL_SECONDS`, each followed by a deep link, because the
knowledge chunker splits on headings. The output is deterministic, so
re-ingesting a video returns `status: unchanged` instead of re-embedding.

- Path: `tree/video/<source>/<video_id>.md`
- `source_type: video`, `tags: [video, <source>]`. Both survive into Qdrant,
  so `kb_search(source_type="video")` finds every video.
- `video_source`, `video_id`, `channel`, `published_at`, `duration_seconds`
  and `captions_source` are in the frontmatter, but kb-api does not index them.

## Statuses

| Condition | HTTP | Body |
|---|---|---|
| transcript found | 200 | `available: true` |
| no transcript | 200 | `available: false, reason: no_transcript` (permanent) |
| unknown URL, bad id or unknown source | 400 | `error: bad_request` |
| source rate-limited or IP-blocked us | 502 | `error: blocked` (transient, never `available: false`) |
| kb-api rejected or failed the write | 502 | `error: ingest_error` |
| anything else upstream | 502 | `error: upstream_error` |

A missing transcript is 200, not 404, because Starlette already uses 404 for an
unmatched route. Callers branch on `available` and treat any non-200 as an error.

`blocked` and `available: false` must never be conflated. One is a fact about a
video. The other is transient and hits every video at once. A caller that files
a block as "no transcript" stops retrying the whole backlog.

## YouTube

Captions come from `youtube-transcript-api`, metadata from `yt-dlp`. There is no
speech-to-text fallback: a video without captions is `no_transcript`.
`captions_source` is always `unknown`, because the library does not say whether
captions were manual or auto-generated.

YouTube blocks caption requests from datacenter IPs (homelab ADR-0009 measured
it from the cluster). Metadata is not blocked. Set either pair below in the
`video2vec-proxy` Secret:

- `WEBSHARE_PROXY_USERNAME` + `WEBSHARE_PROXY_PASSWORD` (preferred: rotating residential)
- `YT_HTTP_PROXY` / `YT_HTTPS_PROXY`

Check with `GET /transcript?video_id=<id>` returning `available: true` before
ingesting in bulk. `GET /video_info` is not a proxy test.

## Adding a source

1. Implement `VideoSource` (`video2vec/sources/base.py`) in
   `video2vec/sources/<name>.py`: URL and id parsing, canonical and deep-link
   URLs, `fetch_segments`, `fetch_metadata`. Raise `TranscriptUnavailable` for
   "this video has none" and `TranscriptBlocked` for rate limits.
2. Register it in `registry()` in `video2vec/sources/__init__.py`.
3. Add parsing cases to `tests/test_video2vec.py`.
4. Add it to the `video` subagent's "Supported sources" line in
   `agent/chart/templates/subagents/video/agent-template.yaml`.

Nothing else changes. The note path, kb-api write and MCP tools are shared.

## Config

| Env | Default | Meaning |
|---|---|---|
| `VIDEO2VEC_DEFAULT_SOURCE` | `youtube` | source of a bare `video_id` |
| `VIDEO2VEC_LANGUAGES` | `en` | comma-separated transcript language preference |
| `VIDEO2VEC_METADATA` | `true` | `false` skips metadata lookups |
| `VIDEO2VEC_HEADING_INTERVAL_SECONDS` | `240` | seconds per `##` section (min 30) |
| `KB_API_URL` | `http://kb-api.ai.svc.cluster.local:3000` | kb-api |
| `KB_API_WRITE_TOKEN` | unset | kb-api bearer token |
| `KB_API_PATH_PREFIX` | `tree/video/` | must sit inside kb-api's `writePolicy.pathPrefixes` |
| `KB_API_TIMEOUT_SECONDS` | `300` | long videos embed many chunks |

## Build and test

```sh
make video2vec-test
make video2vec-build      # local arch
make video2vec-push       # amd64, to GHCR
```

Deployed by the knowledge-agent chart (`video2vec.enabled`) in the application
release, next to kb-api. See `../../README.md`.
