"""Chat with Ask AtliQ in the terminal.

Run:  python scripts/chat.py      (type 'exit' to quit, 'sql' to see the last query)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from askatliq.agent import AskAtliq  # noqa: E402

import os  # noqa: E402
if not os.getenv("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY is missing. Add a line ANTHROPIC_API_KEY=your_key to .env, save it, and run again.")

bot = AskAtliq()
last = None
print("Ask AtliQ: hi! Ask me about sales, products, customers or the website. ('exit' to quit)\n")
while True:
    try:
        q = input("You: ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if q.lower() in {"exit", "quit"}:
        break
    if q.lower() == "sql":
        for item in (last.queries if last else []):
            print(f"\n-- {item['purpose']}\n{item['sql']}\n" + (f"-- ERROR: {item['error']}\n" if item.get("error") else ""))
        continue
    if not q:
        continue
    last = bot.ask(q)
    print(f"\nAsk AtliQ: {last.text}\n")
    if last.queries:
        print(f"  ({len(last.queries)} SQL quer{'y' if len(last.queries) == 1 else 'ies'} run, type 'sql' to see)\n")
