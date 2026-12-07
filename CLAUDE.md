# Claude.md

Reference `.ai/prd.md`

`kb/` - knowledge bank source code
`tree/` - knowledge tree (information sources / obsidian vault)
`chart` - helm chart for knowledge tree database and read mcp server.
`agent/` - harness for the knowledge agent, the only agent that writes to the knowledge
database, plus the doc2vec and video2vec indexers (`agent/apps/video2vec/`). Other writers
(`kb sync`, video2vec, n8n) go through kb-api. For more information look at the
[README.md](./agent/README.md)

## Knowledge Bank Commands

