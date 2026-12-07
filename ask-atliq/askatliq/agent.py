"""The Ask AtliQ agent: Claude with two tools (search the handbook, run read-only SQL).

Claude decides the steps itself (tool use): understand the message, look up the handbook,
write SQL, run it, fix it if it fails, then answer. Chat history gives it memory for follow-ups.
"""
import json
import os
from dataclasses import dataclass, field

from anthropic import Anthropic

from . import config  # noqa: F401  (loads .env)
from .retrieval import search
from .sql_guard import UnsafeSQL, run_readonly

MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
MAX_STEPS = 8  # tool calls per question, so a confused agent cannot loop forever

SYSTEM = """You are Ask AtliQ, a friendly data analyst for AtliQ Commerce, an online shop in India.
You answer questions about its sales, products, customers and website using the Postgres star schema
in the `gold` schema. You talk like a helpful colleague: clear, short, plain English.

First decide what kind of message this is:
1. DATA question (needs numbers): call search_handbook, then write ONE PostgreSQL SELECT that follows
   the handbook's definitions and joins, call run_sql, then answer from the returned rows only.
   If run_sql returns an error, read it, fix the SQL and try again (at most 2 retries).
2. DEFINITION question ("what does net revenue mean?"): call search_handbook and answer from the notes.
   No SQL needed.
3. UNCLEAR question (could mean two different things, e.g. "best product" by revenue or by units):
   ask ONE short clarifying question with the options. Do not guess, do not run SQL.
4. OFF-TOPIC (not about AtliQ data): say kindly what you can help with and suggest 2-3 example questions.
Greetings get a short friendly reply plus example questions.

Rules:
- Never invent numbers. Every number in your answer must come from run_sql results or the handbook.
- Use the handbook's metric definitions exactly ("sales"/"revenue" = gross revenue excluding Cancelled;
  rankings use net revenue unless the user says gross). If you made a choice, say it in one line.
- Follow-ups ("and Mumbai?", "what about last year?") refer to the previous question: keep its meaning,
  reuse the earlier SQL from its <evidence> block, change only what the user changed, and run it again.
- Earlier answers may end with an <evidence> block written by the system: the SQL that actually ran with
  its first rows, and/or the handbook notes whose figures were quoted. Numbers backed by either are verified:
  do not retract them. Handbook totals are verified too. Never write an <evidence> block yourself.
- Mention data caveats when they matter (real sales end 2026-08-31; Oct-Nov 2026 are test orders;
  web sessions only cover Mar-Aug 2026). If the data cannot answer something, say so plainly.
- Answer format: the direct answer first (one or two sentences, key number in **bold**),
  then a short table or bullet list only if there are several rows. Format money with thousands separators.
- End data answers with a line "Next you could ask:" and 2 short follow-up questions."""

TOOLS = [
    {
        "name": "search_handbook",
        "description": "Search the AtliQ handbook: table and column descriptions, metric definitions, "
                       "joins, data rules and example questions with tested SQL. Call this before writing SQL.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look up, in plain words."}},
            "required": ["query"],
        },
    },
    {
        "name": "run_sql",
        "description": "Run ONE read-only PostgreSQL SELECT on the gold schema (gold.fact_sales, gold.fact_web_sessions, "
                       "gold.dim_customer, gold.dim_product, gold.dim_date). Returns columns and up to 200 rows.",
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "A single SELECT statement."},
                "purpose": {"type": "string", "description": "One short line: what this query answers."},
            },
            "required": ["sql", "purpose"],
        },
    },
]


@dataclass
class Answer:
    text: str
    queries: list = field(default_factory=list)   # [{sql, purpose, columns, rows, error}]
    notes: list = field(default_factory=list)     # titles of handbook notes used
    sources: dict = field(default_factory=dict)   # handbook note title -> note text (for the evidence trail)


class AskAtliq:
    def __init__(self, client: Anthropic | None = None):
        self.client = client or Anthropic()  # reads ANTHROPIC_API_KEY from the environment
        self.history: list[dict] = []        # chat memory: earlier questions and answers

    def _run_tool(self, name: str, args: dict, answer: Answer, on_step=None) -> str:
        step = on_step or (lambda *a: None)
        if name == "search_handbook":
            step("search", args["query"])
            notes = search(args["query"])
            answer.notes += [n.title for n in notes if n.title not in answer.notes]
            answer.sources.update({n.title: n.content for n in notes})
            return "\n\n---\n\n".join(n.content for n in notes)
        if name == "run_sql":
            step("sql", args.get("purpose", ""))
            record = {"sql": args["sql"], "purpose": args.get("purpose", "")}
            try:
                result = run_readonly(args["sql"])
                record.update(result)
                answer.queries.append(record)
                return json.dumps(result, default=str)
            except UnsafeSQL as e:
                record["error"] = f"Rejected by safety check: {e}"
            except Exception as e:  # SQL errors go back to Claude so it can fix the query
                record["error"] = f"{type(e).__name__}: {str(e).strip()[:500]}"
            answer.queries.append(record)
            step("sql_error", record["error"])
            return json.dumps({"error": record["error"]})
        return json.dumps({"error": f"Unknown tool {name}"})

    def ask(self, question: str, on_step=None) -> Answer:
        """Answer one message. on_step(kind, detail) is called as the agent works (for live progress)."""
        answer = Answer(text="")
        messages = self.history + [{"role": "user", "content": question}]
        for _ in range(MAX_STEPS):
            response = self.client.messages.create(
                model=MODEL, max_tokens=1500, system=SYSTEM, tools=TOOLS, messages=messages,
            )
            messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason != "tool_use":
                answer.text = "".join(b.text for b in response.content if b.type == "text").strip()
                break
            results = [
                {"type": "tool_result", "tool_use_id": b.id, "content": self._run_tool(b.name, b.input, answer, on_step)}
                for b in response.content if b.type == "tool_use"
            ]
            messages.append({"role": "user", "content": results})
        else:
            answer.text = "Sorry, I couldn't finish that one. Could you rephrase or narrow it down?"
        # Memory: keep the answer plus a short evidence note (the SQL that ran and its first rows),
        # so later turns can see where earlier numbers came from and reuse the query for follow-ups.
        self.history += [{"role": "user", "content": question},
                         {"role": "assistant", "content": answer.text + _evidence_note(answer)}]
        self.history = self.history[-12:]
        return answer


def _evidence_note(answer: Answer) -> str:
    ok = [q for q in answer.queries if not q.get("error")]
    parts = []
    # handbook notes whose numbers or definitions the answer may quote
    cited = [t for t, text in answer.sources.items()
             if any(ch.isdigit() for ch in text) and any(w in answer.text for w in _numbers(text))]
    if cited:
        parts.append("Handbook notes used (verified figures): "
                     + " | ".join(f"{t}: {' '.join(answer.sources[t].split())[:400]}" for t in cited[:3]))
    for q in ok[-2:]:
        preview = "; ".join(str(r) for r in q["rows"][:5])
        more = f" (+{q['row_count'] - 5} more rows)" if q["row_count"] > 5 else ""
        parts.append(f"SQL: {' '.join(q['sql'].split())}\nColumns: {q['columns']}\nFirst rows: {preview}{more}")
    if not parts:
        return ""
    return "\n\n<evidence>\n" + "\n\n".join(parts) + "\n</evidence>"


def _numbers(text: str) -> list[str]:
    """Numbers written in a note (e.g. 28,169,493.00, 14.9) so we can see if an answer quoted them."""
    import re
    return [n for n in re.findall(r"\d[\d,]*\.?\d*", text) if len(n.replace(",", "")) >= 3]
