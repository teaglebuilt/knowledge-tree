---
name: collect
description: Get a product's official documentation indexed into the `documentation` collection by doc2vec. Use when the user asks to collect, index, add or refresh the docs for a product, library or tool, or when a query found no docs for a product the user cares about.
---

# Collect

doc2vec crawls documentation sites and indexes every page into the
`documentation` collection on a schedule. The sources it crawls are listed in
git, in the knowledge-agent chart's `doc2vec.sources` values. Collecting a
product means getting a correct entry into that list.

The `documentation` subagent does the research. You hand it the request and
turn its answer into the change the user needs.

## Steps

1. **Delegate.** Call the `documentation` subagent with the product, and the
   version and docs URL if the user gave them:
   `{"product": "cilium", "version": "stable", "docs_url": "https://docs.cilium.io/en/stable/"}`
2. **Act on its `status`.**

   | Status | What to do |
   |---|---|
   | `indexed` | Already searchable. Show the sample URLs and run the user's question through the `query` skill if they had one. |
   | `proposed` | Show the `source` entry as YAML, ready to add to `doc2vec.sources` (below). Say it is searchable after the next scheduled sync once merged. |
   | `nothing_found` | No official docs exist. Say so; do not substitute a blog or mirror. |
   | `failed` | Relay the `errors` and stop. |

3. **Format a `proposed` source** exactly like this, for
   the deployment's `doc2vec.sources` values (homelab overlay, or
   `agent/chart/values.yaml` when no overlay override is set):

   ```yaml
   - product: cilium
     version: stable
     url: https://docs.cilium.io/en/stable/
     sitemapUrl: https://docs.cilium.io/sitemap.xml   # only if the subagent found one
   ```

## Rules

- Never invent a source entry yourself; always use the subagent's result.
- Never add credentials, `${...}` placeholders or non-`https` URLs to a source.
- One product per request. For several, delegate once per product.
