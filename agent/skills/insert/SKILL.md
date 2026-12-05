---
name: insert
description: Store one sourced markdown document in the `knowledge` collection with kb_store_document and verify it. Use when the user asks to save, store or remember an external article, page or reference so other agents can find it with kb_search. Not for vendor documentation sets (use `collect`) and not for the author's own notes, which belong in the git vault.
---

# Insert

`kb_store_document` writes one markdown document straight into the vector
store. It is the agent write path: it is searchable immediately, but it is
**not** a file in the git vault. The author's own notes live in `tree/` in
git and are indexed by `kb sync`; tell the user to add those there.

## What you may store

The write MCP enforces a policy. A request outside it is `rejected`, so get
it right first time:

| Field | Rule |
|---|---|
| `path` | Under `tree/agent/`. Lowercase `[a-z0-9._/-]`, ends in `.md`. |
| `source_url` | Required, `http(s)`. The page the content came from. |
| `source_type` | `article` |
| size | At most 512 KiB of markdown. |

Path layout: `tree/agent/<domain>/<slug>.md`, where `<domain>` is the
top-level vault folder the topic belongs to (`networking`, `security`,
`infrastructure`, `ai`, …) and `<slug>` is a short, stable name for the
source (`cilium-clustermesh-ha.md`). The same source must always map to the
same path: storing it again then replaces it instead of duplicating it.

## Steps

1. **Check for an existing copy.** `kb_search` for the source's title. If a
   note already covers it, tell the user and stop unless they want it anyway.
2. **Prepare the markdown.** One `#` title, then the content. Keep headings,
   code blocks, tables, commands and version numbers exactly. Remove
   navigation, ads and cookie banners. Do not summarize unless asked.
3. **Store it.** `kb_store_document(path, markdown, source_url, title,
   source_type="article", tags=[...])`.
4. **Handle the receipt.**
   - `ingested` or `unchanged`: go to step 5.
   - `rejected`: the policy refused it. Fix the field the error names and
     retry once.
   - `failed` with `retryable: true`: retry once.
   - anything else: report the error and stop.
5. **Verify.** `kb_document_status(path)`. It is stored only if `exists` is
   true and `doc_hash` matches the receipt.
6. **Report** the path, `doc_hash` and chunk count. Never claim a document
   is stored without both the receipt and the verification.

## Never store

Secrets, credentials, tokens, personal data, chat transcripts or memories,
or content the user did not ask you to keep.
