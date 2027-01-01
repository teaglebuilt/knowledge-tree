# Plan 0001: Continuously grow the knowledge base with feeds and a harvester

## Status
Proposed (phase 0 done 2026-12-31)

## Goal
Grow the `knowledge` collection without a laptop in the loop. There are two paths:

- **Scheduled.** Sources declared in git are harvested on a cron.
- **Ad-hoc.** You ask knowledge-agent to "learn about X now". It can then turn that request
  into a recurring feed.

All model calls run on the self-hosted vLLM (`llmd-vllm-config`), so the marginal cost
is zero.

## Constraints

| Constraint | Consequence |
|---|---|
| vLLM serves Qwen3-8B-AWQ with 32k context (`--max-model-len 32768`) | An agent that crawls 20 pages and writes notes overflows context and misuses tools. Harvesting is plain code. The LLM only does small per-document steps. |
| kagent 1.0.1 has no scheduling CRD (Agent, AgentTemplate, Harness, ModelConfig, EgressPolicy, …) and the clusters run no Argo Workflows or KEDA | Schedules are Kubernetes CronJobs. n8n keeps the YouTube workflow it already runs. |
| video2vec precedent: the transcript never passes through a model | The same applies here. Scraped markdown is stored verbatim. The LLM adds metadata, plus an optional summary. |
| Git is the inventory of what gets crawled (doc2vec's `doc2vec.sources` values) | Feeds live in `agent/chart/sources/feeds.yaml` and change only through a PR. Agents propose entries, they never write them. |
| One chunker and one embedding space (`kb.chunk`, bge-small 384-d) | Every write goes through `POST /v1/documents` on kb-api. The harvester never embeds anything itself. |
| vLLM serves no embedding model | Firecrawl features that need embeddings fail. Markdown scrape, crawl, map, search and JSON extract work. |

## Architecture

```mermaid
flowchart LR
  F[sources/feeds.yaml<br/>git, PR-reviewed] -- helm --> CJ[CronJob per feed<br/>staggered]
  CJ --> H[feed2kb harvest]
  H -- discover --> SRC[(rss / sitemap / github releases / arxiv / search)]
  H -- GET /v1/documents/status --> API[kb-api]
  H -- scrape markdown --> FC[Firecrawl]
  H -- enrich: tags, branch, summary --> V[vLLM]
  H -- POST /v1/documents --> API
  API -- chunk + embed + upsert --> Q[(Qdrant knowledge)]

  U[user] --> KA[knowledge-agent]
  KA -- harvest skill --> H
  KA -- A2A: JS/login pages --> SA[scraping-service-agent]
  KA -- insert --> API
  KA -- proposes feeds.yaml entry --> U
  SC[weekly CronJob] -- A2A --> KS[knowledge-scout-agent]
  KS -- proposed feeds --> U
```

### Feed schema (`agent/chart/sources/feeds.yaml`)

```yaml
- id: cilium-releases          # stable; used in paths and the CronJob name
  kind: github-releases        # rss | sitemap | page | github-releases | arxiv | search
  target: cilium/cilium        # URL, repo, query or arXiv category, depending on kind
  branch: networking           # tree/ branch; validated against tree/branches.yaml
  schedule: "41 4 * * *"       # stagger off doc2vec (17 3 * * *)
  maxItems: 10                 # per run
  mode: verbatim               # verbatim | summary | schema
  schema: {}                   # only for mode: schema (Firecrawl JSON format)
  tags: [cilium, release]
  enabled: true
```

### Storage contract

- Path: `tree/feeds/<branch>/<feed-id>/<slug>.md`. The slug comes from the source URL, so
  re-harvesting the same item replaces it instead of duplicating it.
- `source_type: feed`. Frontmatter carries `feed_id`, `source_url`, `fetched_at`, `tags`,
  and `summary` when there is one.
- Dedupe: if `GET /v1/documents/status` reports the path, the item is skipped before any
  scrape. A failed scrape leaves the path absent, so the next run retries it. This is the
  same rule the n8n YouTube workflow follows.

## Components

### 1. `feed2kb` app (`agent/apps/feed2kb/`)
A sibling of video2vec, built as one image with two entrypoints:

- `python -m feed2kb run --feed <id>`, for the CronJobs.
- An HTTP/MCP server with a `harvest(feed | url | query, max_items)` tool, for knowledge-agent.

The pipeline for each item is discover, then dedupe, then scrape (Firecrawl `/v2/scrape`,
markdown), then enrich, then store.

The enrich step is one vLLM call per document with a fixed JSON schema
(`tags`, `branch`, `summary`). If vLLM is down or returns invalid JSON, the document is
stored without enrichment, so a model failure never drops content.

### 2. Helm templates (`agent/chart/templates/feed2kb/`)
- One CronJob per enabled feed, rendered from `feeds.yaml`. Each has
  `concurrencyPolicy: Forbid` and a deadline that matches `maxItems`.
- A Deployment and Service for the MCP server.
- A CiliumNetworkPolicy allowing egress to DNS, kb-api, Firecrawl, the ai-gateway
  `/vllm` route, and the public internet on 80/443 for discovery.
- Writes use the `kb-api-write-token` Secret.

### 3. kb-api write policy (knowledge-tree chart)
Add `tree/feeds/` to `api.writePolicy.pathPrefixes` and allow `source_type: feed`.

### 4. `harvest` skill (`agent/skills/harvest/`)
Three paths in knowledge-agent:

| Request | Action |
|---|---|
| "learn about X now" | `harvest(query=X)`, or for one article, `insert` |
| page needs a browser or login | A2A to `scraping-service-agent`, then `insert` |
| "keep me updated on X" | Writes a `feeds.yaml` entry and returns it as YAML for a PR, like `collect` does for doc2vec |

### 5. Scheduled agent turns (judgment only)
- **Weekly scout.** A CronJob sends one message over A2A to `knowledge-scout-agent`:
  "find gaps in branch B, propose up to 5 feeds".
- **Weekly digest.** A CronJob in feed2kb writes `tree/feeds/_digest/<yyyy-ww>.md`, listing
  documents harvested that week grouped by branch, with summaries.
- Each is a single bounded task that fits in 32k context. A2A uses `/agents/{ns}/{name}`
  with the A2A 1.0 header, as `agents/.taskfiles/evals/scripts/invoke.sh` does.

## Phases

### Phase 0: everything on vLLM (done 2026-12-31)
- `scraping-service-agent` now uses `llmd-vllm-config`:
  - homelab `platform/ai/kubernetes/agents/kustomization.yaml`
  - agents branch `scraper-vllm`
- Firecrawl uses vLLM through `http://ai-gateway-mesh.ai.svc.cluster.local/vllm/v1`
  (`OPENAI_BASE_URL`, `MODEL_NAME=vllm-selfhosted`, placeholder `OPENAI_API_KEY`).
- The `vllm-selfhosted` AgentgatewayBackend routes `/v1/responses` as `Passthrough`.
  Firecrawl's AI SDK uses the Responses API, and the gateway's `Responses` parser rejects
  its input shape.
- Tested: Firecrawl `/v2/scrape` with JSON format returns structured output, and an A2A
  task to the scraper returns strict JSON with `model: llmd-vllm-config`.

### Phase 1: feed2kb core (`rss`, `github-releases`)
- The app, its CLI, and unit tests for discovery, slugging and dedupe against a fake kb-api.
- Acceptance: running `feed2kb run --feed cilium-releases` twice stores N documents on the
  first run and skips all N on the second, with no scrapes.

### Phase 2: scheduling and write policy
- CronJob template, network policy, and the kb-api `tree/feeds/` prefix.
- Acceptance: three feeds run overnight, and `kb_search` returns their documents the next
  morning.

### Phase 3: ad-hoc path
- feed2kb MCP server, the `harvest` skill, and the "subscribe" flow that proposes a
  `feeds.yaml` entry.
- Acceptance: "learn about X" stores at least 3 sourced documents. "keep me updated on X"
  returns a valid feed entry that passes the schema check.

### Phase 4: more kinds and the judgment loop
- `sitemap`, `arxiv`, `search` and `page` (change detection via `doc_hash`).
- The weekly scout and digest CronJobs.

### Phase 5: evals
- A retrieval eval in evalkit: for each feed, a question answerable only from harvested
  content, scored on whether `kb_search` returns the expected path in the top 5.
- An extraction-accuracy check for `mode: schema` feeds. In the phase 0 smoke test the 8B
  model returned the wrong link text.

## Open items
- **The Firecrawl ConfigMap template fix is not in git.**
  - The vendored chart under `platform/automation/kubernetes/apps/firecrawl/charts/` is
    ignored by homelab `.gitignore` (`platform/**/charts/`).
  - The template now renders every `config:` key. Before this, it dropped `SEARXNG_ENDPOINT`,
    `OPENAI_BASE_URL` and `MODEL_NAME`.
  - Track that chart, or patch the ConfigMap in the kustomization.
- **Merge the agents `scraper-vllm` branch and publish shared-agents**, then drop the homelab
  `valuesInline` override.
- **Telemetry gap.** `Passthrough` on `/v1/responses` means the gateway records no token
  usage for Firecrawl's LLM calls. Revisit when agentgateway's Responses parser accepts the
  AI SDK's input shape.
- **Embeddings.** Either serve an embedding model on vLLM or accept that Firecrawl's
  embedding-backed features stay off.
- **Extraction quality on 8B.** Keep scheduled feeds on `verbatim`. Use `mode: schema` only
  where an eval shows it is accurate enough.
