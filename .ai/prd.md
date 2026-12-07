# Knowledge Management

This is a git backed repository for knowledge management. This is also the configuration, and location for building tools, skills, etc...to interact with the knowledge adleast for starters. Also have agents we can use as experts on subjects of this knowledge.

Obsidian / Obsidian TUI is the client facing tool for interacting with it.

Knowledge management also connects to both internal and external vector storage.

- Quadrnt ($HOME/github/teaglebuilt/homelab)


## Connecting all sources of information

- Markdown data stored in this repo.
- PDFs stored in this repo and other sources
- Ebooks, PDFs (Macos Books App) how can this be stored? Make copies and move into this repo? Or reference path when running some ingest skill?
- The Obsidian vault is the knowledge tree and the author's source of truth, but not the only content in the knowledge DB (Qdrant). The `knowledge` collection also holds content written only to Qdrant: articles stored by the knowledge agent (`tree/agent/`) and video transcripts from video2vec (`tree/video/<source>/`). Separate collections serve specific RAG uses: `documentation` (vendor docs, indexed by doc2vec) and `chatgpt_history` (imported conversations). The knowledge agent reads `knowledge` and `documentation`, but writes only to `knowledge`.