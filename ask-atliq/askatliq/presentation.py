"""Helpers that turn an agent answer into a nice chat message: follow-ups, tables, charts."""
import re

import pandas as pd

TIME_COLUMNS = {"year_month", "month", "date", "order_date", "session_date", "day", "week", "year", "quarter"}


def split_followups(text: str) -> tuple[str, list[str]]:
    """Take the 'Next you could ask:' list off the answer and return it separately (shown as buttons)."""
    m = re.search(r"\n\s*\**next you could ask:?\**\s*\n(?P<items>(?:\s*[-*•\d.]+\s+.+\n?)+)\s*$", text, re.I)
    if not m:
        return text, []
    items = [re.sub(r"^\s*(?:[-*•]|\d+\.)\s+", "", line).strip().strip("*")
             for line in m.group("items").strip().splitlines() if line.strip()]
    return text[: m.start()].rstrip(), [i for i in items if i][:3]


def to_frame(query: dict) -> pd.DataFrame | None:
    if query.get("error") or not query.get("rows"):
        return None
    return pd.DataFrame(query["rows"], columns=query["columns"])


def chart_spec(df: pd.DataFrame | None) -> dict | None:
    """Decide if a result deserves a chart: a label column plus 1-3 number columns, 2-60 rows."""
    if df is None or not 2 <= len(df) <= 60:
        return None
    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
    labels = [c for c in df.columns if c not in numeric]
    if not labels:  # e.g. year as a number: treat the first column as the label
        if df.columns[0].lower() in TIME_COLUMNS and len(numeric) >= 2:
            labels, numeric = [df.columns[0]], numeric[1:]
        else:
            return None
    numeric = [c for c in numeric if not c.lower().endswith("_id")][:3]
    if not numeric:
        return None
    x = labels[0]
    kind = "line" if x.lower() in TIME_COLUMNS or "date" in x.lower() or "month" in x.lower() else "bar"
    return {"x": x, "y": numeric, "kind": kind}
