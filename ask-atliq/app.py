"""Ask AtliQ: chat with the AtliQ Commerce data.  Run:  streamlit run app.py"""
import os
import time
import traceback
import uuid

import altair as alt
import pandas as pd
import sqlglot
import streamlit as st

# On Streamlit Community Cloud the settings live in "Secrets", not in .env.
# Copy them into environment variables BEFORE the askatliq modules read them.
try:
    for _key, _value in st.secrets.items():
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(_key, str(_value))
except Exception:  # no secrets file (local run): .env is used instead
    pass

from askatliq import config  # noqa: F401  (loads .env)
from askatliq.agent import AskAtliq
from askatliq.feedback import save_feedback
from askatliq.presentation import chart_spec, split_followups, to_frame

MAX_QUESTIONS = int(os.getenv("DEMO_MAX_QUESTIONS", "25"))  # per visitor, keeps the API bill small
EXAMPLES = [
    "Which city had the highest net revenue in 2025?",
    "Show the monthly net revenue trend",
    "What's the difference between gross and net revenue?",
    "Which device converts best on the website?",
]
STEP_LABELS = {"search": "Searching the handbook", "sql": "Running SQL", "sql_error": "Fixing a query"}

st.set_page_config(page_title="Ask AtliQ", page_icon="💬", layout="centered")

# ---------- session state: one agent (with its own memory) per visitor ----------
if "bot" not in st.session_state:
    st.session_state.bot = AskAtliq()
    st.session_state.messages = []   # [{role, text, followups, queries, notes, question}]
    st.session_state.session_id = uuid.uuid4().hex[:12]
    st.session_state.asked = 0
    st.session_state.pending = None


def new_chat() -> None:
    for key in ["bot", "messages", "pending"]:
        st.session_state.pop(key, None)


def queue(question: str) -> None:
    st.session_state.pending = question


# ---------- sidebar ----------
with st.sidebar:
    st.markdown("### 💬 Ask AtliQ")
    st.caption("Ask about AtliQ Commerce's sales, products, customers and website in plain English. "
               "Answers come from real SQL on a Postgres star schema, with the query shown.")
    st.button("➕ New chat", on_click=new_chat, width="stretch")
    st.markdown("**Try asking**")
    for ex in EXAMPLES:
        st.button(ex, on_click=queue, args=(ex,), width="stretch", key=f"ex_{ex}")
    st.divider()
    st.caption("Data: Jan 2025 – Aug 2026 sales (Oct–Nov 2026 are test orders); website visits Mar–Aug 2026. "
               "Read-only: the assistant can only run SELECT queries on the gold tables.")
    counter = st.empty()  # filled in at the end, after this run's question is counted


def pretty_sql(sql: str) -> str:
    try:
        return sqlglot.transpile(sql, read="postgres", write="postgres", pretty=True)[0]
    except Exception:
        return sql


# ---------- charts: keep the query's order (biggest first), one brand colour ----------
def make_chart(df, spec):
    long = df.melt(id_vars=[spec["x"]], value_vars=spec["y"], var_name="measure", value_name="value")
    tooltip = [spec["x"], "measure", alt.Tooltip("value:Q", format=",.2f")]
    color = (alt.Color("measure:N", scale=alt.Scale(range=["#4F46E5", "#14B8A6", "#F59E0B"]),
                       legend=alt.Legend(orient="top", title=None))
             if len(spec["y"]) > 1 else alt.value("#4F46E5"))
    if spec["kind"] == "line":
        chart = alt.Chart(long).mark_line(point=True).encode(
            x=alt.X(f"{spec['x']}:O", title=None, sort=None), y=alt.Y("value:Q", title=None), color=color, tooltip=tooltip)
    else:
        chart = alt.Chart(long).mark_bar(cornerRadiusEnd=3).encode(
            y=alt.Y(f"{spec['x']}:N", title=None, sort=None), x=alt.X("value:Q", title=None),
            color=color, yOffset="measure:N" if len(spec["y"]) > 1 else alt.Undefined, tooltip=tooltip)
    return chart.properties(height=min(40 + 28 * len(df) * len(spec["y"]), 420) if spec["kind"] == "bar" else 300)


# ---------- render one assistant message ----------
def render_answer(i: int, msg: dict) -> None:
    st.markdown(msg["text"])
    good = [q for q in msg["queries"] if not q.get("error")]
    if good:
        last = good[-1]
        df = to_frame(last)
        spec = chart_spec(df)
        if spec:
            st.altair_chart(make_chart(df, spec), width="stretch")
        with st.expander(f"🔍 Show SQL ({len(good)} quer{'y' if len(good) == 1 else 'ies'})"):
            for q in good:
                if q.get("purpose"):
                    st.caption(q["purpose"])
                st.code(pretty_sql(q["sql"]), language="sql")
            if df is not None and len(df) > 1:
                money = {c: st.column_config.NumberColumn(format="localized")
                         for c in df.columns if pd.api.types.is_float_dtype(df[c])}
                st.dataframe(df, hide_index=True, width="stretch", column_config=money)
    if msg["notes"]:
        with st.expander("📚 Handbook notes used"):
            st.markdown("\n".join(f"- {t}" for t in msg["notes"]))
    if msg["followups"]:
        cols = st.columns(len(msg["followups"]))
        for c, f in zip(cols, msg["followups"]):
            c.button(f, key=f"fu_{i}_{f}", on_click=queue, args=(f,), width="stretch")
    rating = st.feedback("thumbs", key=f"fb_{i}")
    if rating is not None and not msg.get("rated"):
        try:
            save_feedback(st.session_state.session_id, msg["question"], msg["text"], msg["queries"], rating)
            msg["rated"] = True
            st.toast("Thanks for the feedback!")
        except Exception:
            st.toast("Couldn't save feedback right now.")


# ---------- header + history ----------
if not st.session_state.messages:
    st.markdown("## 💬 Ask AtliQ")
    st.markdown("Hi! I'm your data analyst for **AtliQ Commerce**. Ask me about revenue, products, cities, "
                "customers or the website funnel. Pick an example on the left, or type your own question.")

for i, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"], avatar="🧑" if msg["role"] == "user" else "💬"):
        if msg["role"] == "user":
            st.markdown(msg["text"])
        else:
            render_answer(i, msg)

# ---------- new question ----------
typed = st.chat_input("Ask about sales, products, customers or the website…")
question = typed or st.session_state.pending
st.session_state.pending = None

if question:
    if st.session_state.asked >= MAX_QUESTIONS:
        st.warning("This demo is limited to a few questions per visit to keep it free. Start a new browser session to continue.")
        st.stop()
    st.session_state.asked += 1
    st.session_state.messages.append({"role": "user", "text": question})
    with st.chat_message("user", avatar="🧑"):
        st.markdown(question)

    with st.chat_message("assistant", avatar="💬"):
        with st.status("Thinking…", expanded=False) as status:
            def on_step(kind: str, detail: str) -> None:
                status.update(label=f"{STEP_LABELS.get(kind, kind)}…")
                status.write(f"**{STEP_LABELS.get(kind, kind)}**: {detail}")
            try:
                answer = st.session_state.bot.ask(question, on_step=on_step)
                status.update(label="Done", state="complete")
            except Exception as e:  # network or API problems: say so plainly
                traceback.print_exc()  # full error in the server log (Manage app), never shown to visitors
                status.update(label="Something went wrong", state="error")
                st.error(f"Sorry, I couldn't answer that right now ({type(e).__name__}). Please try again.")
                st.stop()

        text, followups = split_followups(answer.text)
        msg = {"role": "assistant", "text": text, "followups": followups, "queries": answer.queries,
               "notes": answer.notes, "question": question}
        st.session_state.messages.append(msg)

        def typing(t: str):  # show the answer word by word, like a chat assistant
            for word in t.split(" "):
                yield word + " "
                time.sleep(0.015)
        placeholder = st.empty()
        with placeholder.container():
            st.write_stream(typing(text))
        placeholder.empty()
        render_answer(len(st.session_state.messages) - 1, msg)

counter.caption(f"Questions this session: {st.session_state.asked}/{MAX_QUESTIONS}")
