"""Settings loaded from .env (never commit .env)."""
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT = Path(__file__).resolve().parents[1]
# utf-8-sig also reads files saved by Windows editors with a hidden "BOM" at the start
load_dotenv(PROJECT / ".env", encoding="utf-8-sig")

HANDBOOK = PROJECT / "knowledge" / "handbook.yaml"
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")  # free, small, 384 numbers per text
EMBED_DIM = 384
ALWAYS_INCLUDE = ["overview", "rule_sql_style", "rule_dates"]  # sent with every question
