# Ask AtliQ — chat with the AtliQ Gold data

Ask a business question in plain English and get an answer with a chart, the SQL behind it, and the
handbook notes it used. Built on top of the Gold star schema from this repo's data pipeline.

**▶ Try it live: [ask-atliq.streamlit.app](https://ask-atliq.streamlit.app/)** (demo: 25 questions per visitor)

![Ask AtliQ answering a question with a table and a ranked bar chart](ask_atliq_demo.png)

> "Which city had the highest net revenue in 2025?" → **Bengaluru, 2,494,654**, with a ranked bar chart,
> the SQL query, and two follow-up questions to click.

## How it works

```mermaid
flowchart LR
    U([User question]) --> A[Claude agent<br/>decides the intent]
    A -->|definition| H[search_handbook<br/>pgvector search]
    A -->|data question| H
    H --> S[run_sql<br/>SQL guard + read-only]
    S --> DB[(Supabase Postgres<br/>gold.* tables)]
    DB --> S --> A
    A -->|unclear| Q[Asks a clarifying question]
    A -->|off-topic| O[Polite refusal]
    A --> R([Answer + chart + SQL + follow-ups])
    R --> F[👍 / 👎 saved to rag.feedback]
```

1. **Knowledge base:** `knowledge/handbook.yaml` holds 42 short notes — tables, columns, metric
   definitions (Gross / Returned / Net revenue), join rules, date rules and tested example queries.
2. **Embeddings:** each note is turned into a 384-number vector (`BAAI/bge-small-en-v1.5`, runs locally,
   free) and stored in Postgres with **pgvector** (HNSW index).
3. **Agent:** Claude (API, tool use) picks the intent — *data*, *definition*, *unclear* or *off-topic* —
   searches the handbook, writes SQL, runs it, fixes its own errors, and answers only from real query results.
4. **Memory:** each answer keeps an evidence trail (the SQL and the first rows), so follow-up questions
   ("and in 2026?", "only Electronics") build on verified numbers instead of guessing.

## Safety

The model writes SQL, so every query passes a guard before it touches the database:

- parsed with **sqlglot** — one statement only, `SELECT` / `UNION` only
- writes, DDL, `COPY`, `SET`, `pg_sleep`, `dblink`, file-reading functions are blocked
- only the 5 `gold.*` tables (or CTEs) are allowed
- runs in a **READ ONLY** transaction, **10 s** timeout, max **200 rows**
- the app logs in as **`ask_reader`**, a limited database login: read `gold.*` and the handbook, insert feedback — nothing else
  ([`sql/app_reader_role.sql`](sql/app_reader_role.sql)); the admin login is only used for the one-time load scripts
- tested: 14 / 14 attack queries blocked, all handbook queries pass

Cost guard: each visitor can ask 25 questions per session (`DEMO_MAX_QUESTIONS`).

## Tech

| Part | Tool |
|---|---|
| Database + vectors | Supabase Postgres + pgvector |
| Embeddings | fastembed (`bge-small-en-v1.5`, 384 dims) |
| LLM | Claude API (tool use) |
| SQL safety | sqlglot + read-only transaction |
| Web app | Streamlit + Altair charts, hosted on Streamlit Community Cloud |

## Folder layout

| Path | What it does |
|---|---|
| `app.py` | Streamlit chat app |
| `askatliq/agent.py` | Claude agent: intents, tools, memory |
| `askatliq/sql_guard.py` | SQL checks + read-only execution |
| `askatliq/retrieval.py` | Vector search over the handbook |
| `askatliq/presentation.py` | Auto charts and follow-up buttons |
| `askatliq/feedback.py` | Saves 👍 / 👎 to `rag.feedback` |
| `knowledge/handbook.yaml` | The 42 handbook notes |
| `sql/app_reader_role.sql` | Creates the app's limited login + feedback table |
| `scripts/load_gold.py` | Loads the 5 Gold tables into Postgres and checks totals |
| `scripts/build_index.py` | Embeds the handbook into pgvector |
| `scripts/chat.py` | Terminal version of the chat |

## Run it locally

```
cd ask-atliq
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # fill in Supabase + Claude API key
python scripts\load_gold.py     # once: Gold tables -> Postgres (8 checks must say OK)
python scripts\build_index.py   # once: handbook -> pgvector
# once, in Supabase SQL Editor: run sql\app_reader_role.sql, then put ask_reader in .env
streamlit run app.py
```

Needs: a Supabase project with the `vector` extension enabled, the Gold Delta export
(`GOLD_PATH`), and a Claude API key. `.env` is git-ignored — never commit it.

## Data notes

Real sales data runs to **2026-08-31**; Oct–Nov 2026 hold a few simulated test orders only.
Revenue definitions match the Power BI dashboard: Gross excludes Cancelled orders, Net = Gross − Returned.
