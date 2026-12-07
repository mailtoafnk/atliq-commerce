"""Try retrieval: show which handbook notes are found for a question.

Run:  python scripts/try_search.py "Which city sold the most in 2025?"
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from askatliq.retrieval import search  # noqa: E402

question = " ".join(sys.argv[1:]) or "Which city had the highest net revenue in 2025?"
print(f"Question: {question}\n")
for n in search(question):
    print(f"  {n.score:.2f}  {n.kind:<8} {n.title}")
