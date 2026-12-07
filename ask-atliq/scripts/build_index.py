"""Embed every handbook note and store it in Supabase (table rag.handbook_notes, pgvector).

Safe to re-run: notes are upserted by id, and notes removed from the handbook are deleted.
Run from the project folder:  python scripts/build_index.py
"""
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from askatliq import config  # noqa: E402
from askatliq.db import connect, to_vector  # noqa: E402
from askatliq.embeddings import embed_notes  # noqa: E402

DDL = f"""
create extension if not exists vector;
create schema if not exists rag;
create table if not exists rag.handbook_notes (
    id          text primary key,
    kind        text not null,
    title       text not null,
    content     text not null,          -- what the assistant reads
    sql         text,                   -- tested SQL, for metric and example notes
    embedding   vector({config.EMBED_DIM}) not null,
    updated_at  timestamptz not null default now()
);
create index if not exists handbook_notes_embedding_idx
    on rag.handbook_notes using hnsw (embedding vector_cosine_ops);
"""


def note_text(n: dict) -> str:
    """The text that represents a note, both for embedding and for the prompt."""
    parts = [n["title"]]
    if n.get("question"):
        parts.append(f"Question: {n['question']}")
    if n.get("text"):
        parts.append(n["text"].strip())
    if n.get("sql"):
        parts.append(f"SQL:\n{n['sql'].strip()}")
    return "\n".join(parts)


def main() -> None:
    notes = yaml.safe_load(config.HANDBOOK.read_text(encoding="utf-8"))
    texts = [note_text(n) for n in notes]
    print(f"Embedding {len(notes)} notes with {config.EMBED_MODEL} (first run downloads the model)...")
    vectors = embed_notes(texts)

    with connect() as conn:
        conn.execute(DDL)
        for n, text, vec in zip(notes, texts, vectors):
            conn.execute(
                """
                insert into rag.handbook_notes (id, kind, title, content, sql, embedding)
                values (%s, %s, %s, %s, %s, %s::vector)
                on conflict (id) do update
                   set kind = excluded.kind, title = excluded.title, content = excluded.content,
                       sql = excluded.sql, embedding = excluded.embedding, updated_at = now()
                """,
                (n["id"], n["kind"], n["title"], text, (n.get("sql") or "").strip() or None, to_vector(vec)),
            )
        conn.execute("delete from rag.handbook_notes where not (id = any(%s))", ([n["id"] for n in notes],))
        total = conn.execute("select count(*) from rag.handbook_notes").fetchone()[0]
    print(f"Done: {total} notes stored in rag.handbook_notes")


if __name__ == "__main__":
    main()
