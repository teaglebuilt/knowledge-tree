# Knowledge Agent

The kagent agents for the knowledge tree, the doc2vec indexer they read
vendor documentation from, video2vec, which stores video transcripts, and
rss2kb, which stores promoted FreshRSS articles. This folder is two things:

- an **Agent Plugins package** (`plugin.json` + `skills/`) that kagent clones
  at a pinned commit and loads into the knowledge-agent, and
- the **`knowledge-agent` Helm chart** (`chart/`) that deploys the agents,
  doc2vec, video2vec (source in [`apps/video2vec/`](apps/video2vec/README.md))
  and rss2kb (source in [`apps/rss2kb/`](apps/rss2kb/README.md)).

The knowledge-tree chart (`../chart`) still owns kb-mcp-read, kb-api and
`kb sync`. This chart only references them.

## Agents

| Agent | Role | Writes? |
|---|---|---|
| `knowledge-agent` | Orchestrator. Answers questions from both stores, stores sourced articles, delegates the rest. Loads the skills below. | `tree/agent/` via kb-mcp-write |
| `documentation` (subagent) | Finds a product's official docs, checks whether doc2vec indexes them, returns a doc2vec source entry. | No |
| `knowledge-scout` (subagent) | Finds gaps in the tree and proposes new, sourced content. | No |
| `video` (subagent) | Resolves the videos a request means and stores their full transcripts via video2vec's `ingest_video`. YouTube today. | `tree/video/<source>/`, written by video2vec, not the agent |

Every subagent is also deployable as a standalone Agent
(`documentationAgent.enabled`, `knowledgeScoutAgent.enabled`,
`videoAgent.enabled`).

## Skills

| Skill | Use it to | Tools |
|---|---|---|
| [`query`](skills/query/SKILL.md) | Answer a question from notes and vendor docs, citing every claim | `kb_search`, `kb_get_document`, `query_documentation`, `get_chunks` |
| [`insert`](skills/insert/SKILL.md) | Store one sourced article under `tree/agent/` and verify it | `kb_store_document`, `kb_document_status` |
| [`collect`](skills/collect/SKILL.md) | Get a product's docs indexed by doc2vec | `documentation` subagent |

## Stores

| Collection | Filled by | Searched with |
|---|---|---|
| `knowledge` | `kb sync` (the git vault) and kb-api writes (n8n, `insert`, video2vec, rss2kb) | kb-mcp-read |
| `documentation` | doc2vec, from `doc2vec.sources` on a schedule | docs-mcp (doc2vec's MCP server) |

`documentation` is one collection for every product; queries filter by
`productName`. It is separate from `knowledge` only because doc2vec's schema
differs (`content`/`url` payloads, its own sync-state points, 1536-dim OpenAI
vectors vs kb's 384-dim bge-small).

## How documentation gets indexed

```mermaid
flowchart LR
  U[user] --> KA[knowledge-agent]
  KA -- collect --> DA[documentation subagent]
  DA -- firecrawl_search / map --> WEB[(vendor site)]
  DA -- query_documentation --> MCP[docs-mcp]
  DA -- source entry --> KA
  KA -- YAML for PR --> U
  U -- PR: doc2vec.sources --> CM[ConfigMap doc2vec-sources]
  CM --> CTL[doc2vec controller]
  CTL -- render --> BR[browserless]
  CTL -- embed --> GW[agentgateway /openai/v1]
  CTL -- upsert --> Q[(Qdrant documentation)]
  MCP --> Q
```

Sources live in git, so git stays the inventory of what is crawled. Chart
defaults are `doc2vec.sources` in `chart/values.yaml`; the homelab overlay
replaces that list, so adding or removing a source is a values change and
does not need a chart republish. The agent cannot change what doc2vec crawls
on its own: the controller API has no authentication and its configs expand
`${ENV}` values, so it is never exposed to an agent.

## How videos get stored

```mermaid
flowchart LR
  U[user] --> KA[knowledge-agent]
  KA -- video --> VA[video subagent]
  N8N[n8n workflow] -- POST /ingest --> V2V
  VA -- ingest_video --> V2V[video2vec]
  V2V -- captions + metadata --> SRC[(YouTube)]
  V2V -- POST /v1/documents --> API[kb-api]
  API -- embed + upsert --> Q[(Qdrant knowledge)]
```

video2vec renders the note in code, so the transcript never passes through a
model. Notes land at `tree/video/<source>/<video_id>.md` with
`source_type: video`. Each platform is a source; see
[video2vec](apps/video2vec/README.md#adding-a-source) to add one.

## How feed articles get stored

```mermaid
flowchart LR
  FY[homelab feeds.yaml] --> FR[(FreshRSS)]
  U[user: star / label kb] --> FR
  TR[feed-agent triage CronJob] -- label kb / kb-skip --> FR
  R[rss2kb CronJob] -- promoted, unhandled --> FR
  R -- short excerpt --> FC[Firecrawl /v2/scrape]
  R -- YouTube --> V2V[video2vec]
  R -- POST /v1/documents --> API[kb-api]
  API --> Q[(Qdrant knowledge)]
  R -- kb-done / kb-failed --> FR
```

The feed-agent (homelab `platform/feed/agent`) decides what is worth keeping;
rss2kb stores it in code. Notes land at
`tree/feeds/<category>/<feed>/<slug>.md` with `source_type: feed`, and a weekly
digest at `tree/feeds/_digest/<year>-w<week>.md`. See
[rss2kb](apps/rss2kb/README.md).


Two releases, like the knowledge-tree chart:

| Cluster | Values |
|---|---|
| mlops (kagent) | `agents.enabled: true`, `doc2vec.enabled: false` |
| application (Qdrant, kb-api) | `agents.enabled: false`, `doc2vec.enabled: true`, `video2vec.enabled: true` |

The mlops release renders a `video2vec` Service with no pods behind it, which
Cilium ClusterMesh routes to application (`video2vec.meshStub`).

Prerequisites on the application cluster, in the chart namespace:

- `doc2vec-database` Secret, key `DATABASE_URL` — a Postgres database and role
  for the controller's run history (add them next to kagent's in homelab
  `data/apps/postgres`).
- `doc2vec-browser` Secret, key `TOKEN` — shared by browserless and the controller.
- `kb-api-write-token` Secret (same token as kb-api), for video2vec's writes.
  kb-api's `api.writePolicy.pathPrefixes` must include `tree/video/`
  (knowledge-tree chart 4.2.0+).
- Optional `video2vec-proxy` Secret. Without it YouTube blocks captions from
  the cluster; see [video2vec](apps/video2vec/README.md#youtube).
- The video2vec image: `make video2vec-push`.
- The controller image `ghcr.io/teaglebuilt/doc2vec:<version>`. Upstream only
  publishes the MCP image, so build the controller from the pinned upstream
  tag: `make doc2vec-build` (local, this machine's arch) or
  `make doc2vec-push` (amd64, pushed to GHCR). The image is private
  by default on GHCR, which is why the controller pulls with `ghcr-secret`.

Prerequisites on mlops:

- `kb-api-write-token` Secret (same token as kb-api), for kb-mcp-write.
- kb-api's agent write policy must allow `tree/agent/` and `article`
  (`api.mcpWrite` in the knowledge-tree chart; on by default from 4.0.0).

Skills load from the digest-pinned `agents.plugin.oci` image. A git
`agents.plugin.commit` is the fallback when `oci` is empty. With neither set,
the knowledge-agent runs on its system prompt, which summarizes the same
procedures.

```bash
helm lint agent/chart
helm template knowledge-agent agent/chart                                   # mlops
helm template knowledge-agent agent/chart \
  --set agents.enabled=false --set doc2vec.enabled=true \
  --set video2vec.enabled=true                                              # application
```