# Knowledge Agent

The kagent agents for the knowledge tree, and the doc2vec indexer they read
vendor documentation from. This folder is two things:

- an **Agent Plugins package** (`plugin.json` + `skills/`) that kagent clones
  at a pinned commit and loads into the knowledge-agent, and
- the **`knowledge-agent` Helm chart** (`chart/`) that deploys the agents and
  doc2vec.

The knowledge-tree chart (`../chart`) still owns kb-mcp-read, kb-api and
`kb sync`. This chart only references them.

## Agents

| Agent | Role | Writes? |
|---|---|---|
| `knowledge-agent` | Orchestrator. Answers questions from both stores, stores sourced articles, delegates the rest. Loads the skills below. | `tree/agent/` via kb-mcp-write |
| `documentation` (subagent) | Finds a product's official docs, checks whether doc2vec indexes them, returns a doc2vec source entry. | No |
| `knowledge-scout` (subagent) | Finds gaps in the tree and proposes new, sourced content. | No |

Both subagents are also deployable as standalone Agents
(`documentationAgent.enabled`, `knowledgeScoutAgent.enabled`).

## Skills

| Skill | Use it to | Tools |
|---|---|---|
| [`query`](skills/query/SKILL.md) | Answer a question from notes and vendor docs, citing every claim | `kb_search`, `kb_get_document`, `query_documentation`, `get_chunks` |
| [`insert`](skills/insert/SKILL.md) | Store one sourced article under `tree/agent/` and verify it | `kb_store_document`, `kb_document_status` |
| [`collect`](skills/collect/SKILL.md) | Get a product's docs indexed by doc2vec | `documentation` subagent |

## Stores

| Collection | Filled by | Searched with |
|---|---|---|
| `knowledge` | `kb sync` (the git vault) and kb-api writes (n8n, `insert`) | kb-mcp-read |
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

Sources live in git, so git stays the inventory of what is crawled. The agent
cannot change what doc2vec crawls on its own: the controller API has no
authentication and its configs expand `${ENV}` values, so it is never exposed
to an agent.

## Deploy

Two releases, like the knowledge-tree chart:

| Cluster | Values |
|---|---|
| mlops (kagent) | `agents.enabled: true`, `doc2vec.enabled: false` |
| application (Qdrant, kb-api) | `agents.enabled: false`, `doc2vec.enabled: true` |

Prerequisites on the application cluster, in the chart namespace:

- `doc2vec-database` Secret, key `DATABASE_URL` — a Postgres database and role
  for the controller's run history (add them next to kagent's in homelab
  `data/apps/postgres`).
- `doc2vec-browser` Secret, key `TOKEN` — shared by browserless and the controller.
- The controller image `ghcr.io/teaglebuilt/doc2vec:<version>`. Upstream only
  publishes the MCP image, so build the controller from the pinned upstream
  tag: `make doc2vec-build` (local, this machine's arch) or
  `make doc2vec-push` (amd64 + arm64, pushed to GHCR). The image is private
  by default on GHCR, which is why the controller pulls with `ghcr-secret`.

Prerequisites on mlops:

- `kb-api-write-token` Secret (same token as kb-api), for kb-mcp-write.
- kb-api's agent write policy must allow `tree/agent/` and `article`
  (`api.mcpWrite` in the knowledge-tree chart; on by default from 4.0.0).

Skills load only after `agents.plugin.commit` is set to a full commit SHA that
contains `agent/skills/`. Until then the knowledge-agent runs on its system
prompt, which summarizes the same procedures.

```bash
helm lint agent/chart
helm template knowledge-agent agent/chart                                   # mlops
helm template knowledge-agent agent/chart \
  --set agents.enabled=false --set doc2vec.enabled=true                     # application
```
