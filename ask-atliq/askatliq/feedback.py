"""Save 👍/👎 feedback in Postgres (table rag.feedback) so we can see which answers to improve."""
import json

from .db import connect

DDL = """
create schema if not exists rag;
create table if not exists rag.feedback (
    id          bigserial primary key,
    created_at  timestamptz not null default now(),
    session_id  text,
    question    text not null,
    answer      text not null,
    sql         jsonb,
    rating      smallint not null check (rating in (0, 1))   -- 1 = thumbs up, 0 = thumbs down
);
"""


def save_feedback(session_id: str, question: str, answer: str, queries: list, rating: int) -> None:
    sql = [q["sql"] for q in queries if not q.get("error")]
    with connect() as conn:
        conn.execute(DDL)
        conn.execute(
            "insert into rag.feedback (session_id, question, answer, sql, rating) values (%s, %s, %s, %s, %s)",
            (session_id, question, answer, json.dumps(sql), int(rating)),
        )
