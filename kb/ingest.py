"""Incremental ingest: walk markdown -> hash-gate -> chunk -> embed -> LanceDB."""
from __future__ import annotations

from pathlib import Path

from . import config, embed, secrets, store
from .chunk import chunk_doc, parse_doc


def _iter_markdown() -> list[Path]:
    files: list[Path] = []
    for d in config.KNOWLEDGE_DIRS:
        base = config.ROOT / d.strip()
        if base.exists():
            files.extend(sorted(base.rglob("*.md")))
    return files


def ingest_one(con, tbl, fp: Path, force: bool = False) -> int | None:
    """Chunk+embed one markdown file. None = encrypted, 0 = unchanged, else chunk count."""
    rel = str(fp.relative_to(config.ROOT))
    raw = fp.read_bytes()
    if secrets.is_encrypted(raw):
        return None

    doc = parse_doc(rel, raw.decode("utf-8", errors="replace"))
    if not force and store.unchanged(con, rel, doc.doc_hash):
        return 0

    chunks = chunk_doc(doc)
    if not chunks:
        return 0

    # Replace any prior version of this doc in both stores.
    store.delete_paths(tbl, [rel])
    vectors = embed.embed([c.text for c in chunks])
    store.upsert_chunks(tbl, chunks, vectors)
    store.record_doc(con, rel, doc.doc_hash, doc.title, doc.tags, len(chunks))
    store.record_chunks(con, chunks)
    print(f"  + {rel}  ({len(chunks)} chunks)")
    return len(chunks)


def run(force: bool = False) -> dict:
    con = store.duck()
    db = store.lance()
    tbl = store.lance_table(db)

    seen: set[str] = set()
    ingested = skipped = locked = 0
    total_chunks = 0

    for fp in _iter_markdown():
        n = ingest_one(con, tbl, fp, force)
        if n is None:
            locked += 1
            continue
        seen.add(str(fp.relative_to(config.ROOT)))
        if n:
            ingested += 1
            total_chunks += n
        else:
            skipped += 1

    # Prune docs deleted from the repo.
    stale = store.known_paths(con) - seen
    if stale:
        store.delete_paths(tbl, list(stale))
        for p in stale:
            con.execute("DELETE FROM chunks WHERE path = ?", [p])
            con.execute("DELETE FROM documents WHERE path = ?", [p])
        print(f"  - pruned {len(stale)} deleted docs")

    con.close()
    print(
        f"\ningest: {ingested} changed, {skipped} unchanged, "
        f"{len(stale)} pruned, {total_chunks} chunks embedded"
    )
    if locked:
        print(f"  {locked} encrypted doc(s) skipped — `make secrets-decrypt` to index them")
    return {"ingested": ingested, "skipped": skipped, "pruned": len(stale),
            "chunks": total_chunks, "encrypted": locked}


def books(force: bool = False, limit: int | None = None, dry_run: bool = False) -> dict:
    """Walk every pdf/epub on the volume; extract -> ingest one book at a time."""
    from . import extract

    decls = extract.discover()
    if limit is not None:
        decls = decls[:limit]
    print(f"books: {len(decls)} found under {config.SOURCE_VOLUME / config.BOOKS_DIR}")

    if dry_run:
        for d in decls:
            print(f"  {d.declared}  ->  {d.target.relative_to(config.ROOT)}")
        return {"found": len(decls)}

    con = store.duck()
    tbl = store.lance_table(store.lance())
    counts = {"extracted": 0, "skipped": 0, "missing": 0, "failed": 0}
    ingested = chunks = 0
    try:
        for i, decl in enumerate(decls, 1):
            print(f"[{i}/{len(decls)}] {decl.declared}")
            status = extract.extract_one(decl, force)
            counts[status] += 1
            if status in ("missing", "failed") or not decl.target.exists():
                continue
            try:
                n = ingest_one(con, tbl, decl.target, force)
            except Exception as e:  # one bad book shouldn't sink the run
                print(f"  ! ingest {decl.target.name}: {type(e).__name__}: {e}")
                counts["failed"] += 1
                continue
            if n:
                ingested += 1
                chunks += n
    finally:
        con.close()

    if ingested:
        store.ensure_fts(tbl)
    print(
        f"\nbooks: {counts['extracted']} extracted, {counts['skipped']} unchanged, "
        f"{counts['missing']} missing, {counts['failed']} failed; "
        f"{ingested} ingested ({chunks} chunks)"
    )
    return {**counts, "ingested": ingested, "chunks": chunks}


def reindex():
    """Rebuild the BM25 full-text index (run after a bulk ingest)."""
    tbl = store.lance_table()
    store.ensure_fts(tbl)
    print(f"reindex: FTS index rebuilt on '{config.LANCE_TABLE}.text'")
