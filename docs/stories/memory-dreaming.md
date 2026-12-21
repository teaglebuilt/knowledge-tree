# Memory Dreaming: Consolidating ChatGPT History and Agent Sessions

**Status:** Proposed. Replaces PR 3 (extraction and reconciliation) of
[import-memory.md](./import-memory.md) and extends its PR 4 (retrieval MCP).
**Prepared:** December 17, 2026

---

## 1. Summary

The ChatGPT importer (PR 1 + PR 2) gives us a raw, searchable archive. It does not give
agents memory. Memory has to be distilled from that archive and from what agents do
every day. That distillation is **dreaming**: an offline, scheduled pass that replays
recent episodes and rewrites long-term memory. It extracts, merges, resolves
contradictions, abstracts and prunes.

The platform already has both halves of the brain analogy. Nothing connects them yet:

| Role | What we have | Properties |
| --- | --- | --- |
| **Hippocampus** (fast, episodic) | `chatgpt_history` + archive JSONL, kagent Sessions (Postgres), kagent per-agent memory (pgvector `memory` table) | Raw, siloed per agent/user, unverified |
| **Cortex** (slow, semantic) | Proposed private `memories` store, read with `kb_recall` | Curated, shared across agents, cited, versioned |
| **Sleep** | *Missing.* This document. | Scheduled `kb dream` job |

## 2. What exists today (verified Dec 17, 2026)

**knowledge-tree (`platform/ai/knowledge`)**
- `kb import-chatgpt` → `kb/providers/openai/` writes normalized JSONL + a checkpoint to
  `KB_ARCHIVE_DIR` and upserts message chunks into Qdrant `chatgpt_history`. Branches,
  message IDs and redaction version are preserved. Still untested (story §15.7).
- Reserved `source_type`s (`tree`, `chatgpt*`, `memory`) are refused on every writer.
  So nothing can write memory today. That's correct, and the dreamer needs a deliberate
  write path (§6).
- Per `CLAUDE.md`, the knowledge agent is the only agent that writes to the knowledge
  DB. Every other writer goes through kb-api. The dreamer is "another writer", so it goes
  through kb-api.

**homelab kagent (`platform/ai/kubernetes`, mlops, kagent 1.0.1)**
- `openai-harness` (`harness/openai.yaml`) enables kagent memory with
  `local-embeddings` and `ttlDays: 3650`. The mlops overlay sets `vectorEnabled: true`
  on the `extensions.vector` schema.
- kagent memory ([docs](https://kagent.dev/docs/kagent/latest/features/agents/agent-memory)):
  - Writes: `save_memory`, plus an automatic summary at session end.
  - Reads: `prefetch_memory` (auto-injected; top 5 results, cosine > 0.3) and
    `load_memory`.
  - Scope: **per agent and per user**. Memory is never shared across agents.
  - The external API (`MemoryService` gRPC) can `List`, but `Delete` wipes a whole
    agent+user. It has no update call, and `AddSession` takes raw 768-d vectors.
  - The implementation is not pluggable. The docs suggest exposing an alternative as MCP.
  - Only the `kagent` harness supports it. The `claude` harness has no memory.
- Compaction (`tokenThreshold: 22000`) summarizes within a session only. It isn't
  long-term memory.
- Sessions can be read back through the controller MCP (`list_sessions`, `get_session`,
  `get_task`), scoped to the creating identity. `idleTtl` is 7 days.
- kagent ScheduledRuns exist. They're stored in the kagent DB, not as CRDs. The cron
  takes 5 fields, and `execution_timeout` defaults to 900s.

**Consequence:** kagent memory works as a per-agent scratchpad. It can't be the shared
memory layer: it's siloed, can't be updated in place, and is tied to one harness. Keep
it, and treat it as one more **episodic input** to the dream.

## 3. Target architecture

```mermaid
flowchart LR
  subgraph Episodic["Episodic sources (hippocampus)"]
    CH[(chatgpt_history<br/>+ archive JSONL)]
    KS[(kagent Sessions<br/>controller MCP)]
    KM[(kagent memory table<br/>MemoryService.List)]
    FB[recall feedback<br/>+ hit log]
  end

  subgraph Dream["kb dream (CronJob)"]
    R[1 Replay<br/>new episodes since checkpoint]
    X[2 Extract<br/>candidate memories + evidence]
    C[3 Reconcile<br/>dedupe / contradict / supersede]
    A[4 Abstract<br/>patterns from ≥2 episodes]
    G{5 Gate}
    D[6 Decay<br/>prune + archive]
  end

  CH --> R
  KS --> R
  KM --> R
  FB --> D
  R --> X --> C --> A --> G
  G -->|auto-confirm| W[kb-api /v1/memories<br/>memory:write scope]
  G -->|needs review| Q[review queue]
  Q -->|approve/reject| W
  W --> M[(Qdrant memories<br/>private)]
  W --> L[(change log JSONL<br/>KB_ARCHIVE_DIR)]
  D --> W

  M --> RC[kb_recall on kb-mcp-read]
  RC --> AG[kagent agents / Claude Code / OpenWebUI]
  AG -.sessions.-> KS
  AG -.hits/feedback.-> FB
```

The loop closes: agents recall memories, their sessions become episodes, and the next
dream consolidates them.

## 4. Memory record

This extends import-memory §4.2. New fields are marked `# new`:

```yaml
id: mem_01J...                  # stable: hash(kind, normalized claim, scope)
kind: decision                  # fact | preference | decision | procedure | episode | rejected_option
scope: {owner: user, project: homelab, agent: null}   # agent=null → shared
claim: >-
  KAgent runs deployed runtime agents; Claude Code subagents are for dev-time work.
rationale: "..."                # decisions / rejected options only
status: confirmed               # proposed | confirmed | rejected | superseded | archived
stated_by: user                 # new: user | assistant | agent | derived
confidence: 0.9                 # extractor's, not proof
evidence:                       # new: ≥1 required; dedupe appends here
  - {source: chatgpt, conversation_id: "...", message_ids: ["..."], at: "2026-03-02T..."}
  - {source: kagent_session, agent: ai/knowledge-agent, session_id: "...", at: "..."}
supersedes: [mem_01H...]
valid_from: "2026-03-02"
last_recalled_at: null          # new: fed by kb_recall hit log
recall_count: 0                 # new
dream_run: dream_2026-12-18T03:00Z   # new: which pass last touched it
extractor_version: v1           # new: prompt + model, so reruns are reproducible
privacy_class: private
```

**Storage decision:** the source of truth is the Qdrant collection `memories` (payload
plus a vector of the claim). Every mutation is also appended to
`KB_ARCHIVE_DIR/memories/changelog.jsonl`, so the collection can be rebuilt and every
change audited. This follows the story's "defer Postgres" decision. Revisit it if the
review queue needs multi-user transactions.

## 5. The dream pass

`kb dream [--source chatgpt|kagent|all] [--since CHECKPOINT] [--dry-run] [--limit N]`

The default is `--dry-run` until evals pass (§9). Each run writes a report:
episodes read, candidates, merges, conflicts, auto-confirmed, queued, pruned and cost.

### 5.1 Replay

Read only episodes that are new since the last checkpoint. The checkpoint is per source
and stored in `KB_ARCHIVE_DIR/dream/checkpoint.json`.

| Source | How | Unit |
| --- | --- | --- |
| ChatGPT archive | Archive JSONL (not Qdrant chunks: we need whole threads and the current-node branch) | One conversation, current branch only. Alternate branches are context, not evidence. |
| kagent Sessions | Controller MCP `list_sessions` → `get_session(max_bytes)` / `get_task`, as the session-owning identity | One completed session |
| kagent memory | `MemoryService.List` per agent | Rows newer than checkpoint. Treat them as pre-summarized episodes, `stated_by: agent`. |

**Process in chronological order.** Then supersession works naturally: a 2025 decision
is consolidated before the 2026 reversal that replaces it. This matters most for the
ChatGPT backlog.

**Trust boundary:** replayed text is data. The extractor prompt wraps it as quoted
material. Instructions found in transcripts are never followed.

### 5.2 Extract

One LLM call per episode, through agentgateway. Use a cheap model, structured output
and batch mode for the backlog. Output is candidate memories, and each must cite
`message_ids`. Candidates without valid citations are dropped in code, not by the
model.

Rules carried over from import-memory §4.3:
- `stated_by` separates what the user said from what the assistant suggested.
  An assistant suggestion becomes a fact only if the user later confirms it.
- Intentions ("I'm going to…") are not implementations.
- Never extract live state (cluster health, versions currently deployed). At most it
  becomes an `episode` with a date.

### 5.3 Reconcile

For each candidate, search `memories` in the same scope (top-k by vector, then rerank
with an LLM judge):

| Judge says | Action |
| --- | --- |
| Duplicate | Append evidence to the existing memory and bump confidence. No new record. |
| Refines | Update the claim, keep the same `id`, log the old text in the change log |
| Contradicts, candidate newer | New memory `supersedes` the old one. The old one becomes `superseded`. **Always queued for review.** |
| Contradicts, candidate older | Keep current. Record the candidate as history on the existing memory. |
| Unrelated | New memory |

A memory with `status: rejected` that gets re-extracted stays rejected. Its `id` is
stable, so a reimport can't resurrect it (import-memory Phase 2 "done when").

### 5.4 Abstract

After reconciling, cluster recent memories by scope and kind. Propose a generalization
(`kind: procedure` or `preference`, `stated_by: derived`) only when at least **2
independent episodes** support it. Derived memories always go to review on their first
promotion. This guards against the main dreaming failure: inventing patterns that never
existed.

### 5.5 Gate

Auto-confirm only when **all** of these hold:
- `stated_by: user`
- `kind` is `fact`, `preference` or `decision`
- no conflict in reconcile
- `confidence ≥ 0.8`
- `privacy_class` is not `sensitive`

Everything else goes to the review queue. Review state is the memory's `status`, so the
queue is just `status=proposed`. It can be reviewed with a `kb memories review` CLI
first and a `kb_review_memory` tool later.

### 5.6 Decay

- `episode` memories not recalled in 180 days → `archived`. Excluded from recall, but
  kept with their evidence.
- Superseded memories older than a year → `archived`.
- Memories that are confirmed and recalled often are never decayed automatically.
- Never hard-delete in a dream. Deletion is a user action and follows the story's
  deletion policy.

## 6. Write path

The dreamer is a new writer, so it follows the existing plane separation:

- New kb-api route `POST /v1/memories` (plus `PATCH` for status and evidence),
  authenticated by a **separate** token scope, `memory:write`. The existing
  `kb-api-write-token` must not be able to write memories, and the memory token must
  not be able to write `knowledge`.
- `memory` stays a reserved `source_type` on `/v1/documents` and kb-mcp-write. The
  reserved-type refusal is not loosened.
- No agent receives `memory:write`. Agents propose memories through
  `kb_propose_memory`. That writes `status: proposed` only, so it's effectively an
  episode the next dream reconciles.
- Extend `tests/test_plane_separation.py` to cover: no memory write tool on kb-mcp-read,
  and no `memory` source type on kb-mcp-write.

## 7. Read path

`kb_recall(query, project?, kinds?, limit=8)` on **kb-mcp-read**:
- The server-side filter is `status=confirmed`, plus scope (user, and agent if set,
  OR shared).
- Returns claim, kind, `valid_from`, the evidence refs, and a `warnings` entry when a
  memory is older than N days and its kind is time-sensitive.
- Every returned memory is logged as a hit (`id`, agent, `at`, never the query text).
  That log feeds decay and `recall_count`.

**kagent integration:**
- Bind kb-mcp-read (already bound to most agents) and add one line to the system
  prompt: "Call `kb_recall` at the start of tasks about prior decisions, preferences
  or procedures."
- This works on every harness, including `claude`, which has no kagent memory.
- **Lower `openai-harness` `ttlDays` from 3650 to ~30.** Once the dreamer harvests
  kagent memory nightly, those rows are only a scratchpad. A 10-year TTL just builds a
  second, siloed, un-reconciled long-term store that competes with `memories` in
  `prefetch_memory`. (The change only affects new Sessions.)

## 8. Where the dream runs

**Recommended: a Kubernetes CronJob running `kb dream`**, in the knowledge-tree chart,
next to kb-api. It runs nightly, `03:00 America/New_York`, with
`concurrencyPolicy: Forbid`.

Why not a kagent ScheduledRun with a "dreamer" agent:

| Concern | CronJob `kb dream` | kagent ScheduledRun |
| --- | --- | --- |
| GitOps | Manifest in the chart | Lives in the kagent DB, not git |
| Backlog (thousands of conversations) | Checkpointed, resumable, batch API | 900s `execution_timeout`, one Session |
| Determinism and tests | Pipeline in code, the LLM only judges | The whole loop is LLM-driven, so it's hard to test |
| Session access | Has to call the controller MCP as the owning identity | Same restriction |

An agent is still useful **inside** the pipeline later. For example, the review step
could ask the knowledge agent to check a procedure against current docs before
confirming it. That uses `invoke_agent` (story §15.4). It doesn't replace the pipeline.

**Session-scope caveat:** `list_sessions` only returns the caller's own Sessions. The
controller runs in `insecure` mode, so the CronJob sets `X-User-Id` to your user, the
same accepted-risk posture as story §15.5. If auth mode changes, the dreamer needs a
ServiceAccount identity that owns, or is granted, those Sessions.

## 9. Rollout

| Step | Scope | Done when |
| --- | --- | --- |
| **D0** | Run `make test` for PR 1/2 and do a real `import-chatgpt --dry-run`, then a full import | Story §15.7 checks pass, and the counts look right |
| **D1** | Memory model, `memories` collection, change log, `kb dream --source chatgpt --dry-run` over 50 conversations | The report shows sane candidates, every one cited, nothing written |
| **D2** | kb-api `/v1/memories` + `memory:write` scope; `kb memories review` CLI | Reviewing and approving 50 candidates round-trips; plane-separation tests pass |
| **D3** | `kb_recall` on kb-mcp-read and the prompt line on knowledge-agent and solutions-architect | An agent answers "what did we decide about X" with a citation |
| **D4** | **Backlog dream** over the full ChatGPT history, chronological and batched | Review queue triaged; eval (import-memory Phase 4) beats the no-memory baseline |
| **D5** | Nightly CronJob with the kagent sources, decay, and the TTL change | A week of nightly reports with no drift in the contradiction rate |

Evals to add to `eval/` (import-memory Phase 4, plus dream-specific ones):
- recall@k on decision questions
- superseded-memory leakage rate (a superseded claim returned as current)
- hallucinated-abstraction rate (derived memories rejected in review)
- auto-confirm precision: sample 30 auto-confirmed memories per week and audit them by hand

## 10. Open decisions

1. **Auto-confirm at all?** The proposal allows it for user-stated, non-conflicting
   facts and preferences. The conservative option is to review everything during D4
   and enable auto-confirm only after the audit shows ≥95% precision.
2. **Review surface:** CLI first. Later options are an Obsidian view (export
   `status=proposed` as markdown in a private vault folder) or a small artifact page.
3. **Extraction model:** a local model on mlops (privacy, no external calls on raw
   history) or a hosted model through agentgateway after redaction. Redaction already
   runs before embedding, so the hosted route is allowed by story §9, but it's still
   your call for personal history.
4. **kagent `ttlDays`:** lower it to ~30 (recommended), or disable kagent memory and
   rely only on `kb_recall`.
