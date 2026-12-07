"""Save 👍/👎 feedback in Postgres (table rag.feedback) so we can see which answers to improve."""
import json

from .db import connect

# The table is created once by sql/app_reader_role.sql; the app only inserts (no CREATE rights needed).


def save_feedback(session_id: str, question: str, answer: str, queries: list, rating: int) -> None:
    sql = [q["sql"] for q in queries if not q.get("error")]
    with connect() as conn:
        conn.execute(
            "insert into rag.feedback (session_id, question, answer, sql, rating) values (%s, %s, %s, %s, %s)",
            (session_id, question, answer, json.dumps(sql), int(rating)),
        )
