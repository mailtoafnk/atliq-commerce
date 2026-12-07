"""Retrieval, the 'R' in RAG: find the handbook notes closest in meaning to a question."""
from dataclasses import dataclass

from . import config
from .db import connect, to_vector
from .embeddings import embed_question


@dataclass
class Note:
    id: str
    kind: str
    title: str
    content: str
    sql: str | None
    score: float  # 1.0 = same meaning, 0 = unrelated


def search(question: str, k: int = 6, conn=None) -> list[Note]:
    """Top-k notes by cosine similarity, plus the few notes every answer needs."""
    vec = to_vector(embed_question(question))
    own = conn is None
    conn = conn or connect()
    try:
        rows = conn.execute(
            """
            (SELECT id, kind, title, content, sql, 1 - (embedding <=> %(v)s::vector) AS score
               FROM rag.handbook_notes
              ORDER BY embedding <=> %(v)s::vector
              LIMIT %(k)s)
            UNION
            (SELECT id, kind, title, content, sql, 1 - (embedding <=> %(v)s::vector)
               FROM rag.handbook_notes
              WHERE id = ANY(%(pinned)s))
            ORDER BY score DESC
            """,
            {"v": vec, "k": k, "pinned": config.ALWAYS_INCLUDE},
        ).fetchall()
    finally:
        if own:
            conn.close()
    return [Note(*r) for r in rows]
