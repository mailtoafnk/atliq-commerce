"""Load the Gold star schema (Delta files) into Postgres, schema `gold`.

Safe to re-run: each table is dropped and rebuilt, then the totals are checked
against the numbers we reconciled in the pipeline project.

Run from the project folder:  python scripts/load_gold.py
Connection settings come from .env (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD, PGSSLMODE).
"""
import os
import sys
from pathlib import Path

import psycopg
import pyarrow as pa
from deltalake import DeltaTable
from dotenv import load_dotenv

PROJECT = Path(__file__).resolve().parents[1]
# utf-8-sig also reads files saved by Windows editors with a hidden "BOM" at the start
load_dotenv(PROJECT / ".env", encoding="utf-8-sig")
GOLD = (PROJECT / os.getenv("GOLD_PATH", "../../atliq_gold_export")).resolve()
REQUIRED = ["PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD"]

TABLES = {  # table -> primary key
    "dim_customer": "customer_id",
    "dim_date": "date_day",
    "dim_product": "product_id",
    "fact_sales": "order_item_id",
    "fact_web_sessions": "session_id",
}

# The numbers we proved in the pipeline project (Databricks = Fabric = Power BI)
EXPECTED = {
    "dim_customer rows": 1000,
    "dim_date rows": 1461,
    "dim_product rows": 60,
    "fact_sales rows": 23051,
    "fact_web_sessions rows": 23193,
    "gross revenue (excl. Cancelled)": 32760622.00,
    "returned revenue": 4591129.00,
    "purchases": 3446,
}


def pg_type(t: pa.DataType) -> str:
    """Translate an Arrow (Delta) column type into a Postgres column type."""
    if pa.types.is_int8(t) or pa.types.is_int16(t) or pa.types.is_int32(t):
        return "integer"
    if pa.types.is_int64(t):
        return "bigint"
    if pa.types.is_floating(t):
        return "double precision"
    if pa.types.is_decimal(t):
        return f"numeric({t.precision},{t.scale})"
    if pa.types.is_boolean(t):
        return "boolean"
    if pa.types.is_date(t):
        return "date"
    if pa.types.is_timestamp(t):
        return "timestamptz" if t.tz else "timestamp"
    if pa.types.is_string(t) or pa.types.is_large_string(t) or str(t) == "string_view":
        return "text"
    raise ValueError(f"No Postgres type mapping for {t}")


def read_delta(path: Path) -> pa.Table:
    """Read only the CURRENT version of a Delta table (the folder also holds old versions)."""
    dt = DeltaTable(str(path))
    try:
        return dt.to_pyarrow_table(engine="datafusion")  # handles deletion vectors
    except TypeError:  # older deltalake versions have no engine argument
        return dt.to_pyarrow_table()


def load_table(cur: psycopg.Cursor, name: str, pk: str) -> None:
    table = read_delta(GOLD / name)
    cols = ", ".join(f'"{f.name}" {pg_type(f.type)}' for f in table.schema)
    names = ", ".join(f'"{f.name}"' for f in table.schema)

    cur.execute(f"drop table if exists gold.{name}")
    cur.execute(f"create table gold.{name} ({cols}, primary key ({pk}))")
    with cur.copy(f"copy gold.{name} ({names}) from stdin") as copy:
        for row in table.to_pylist():
            copy.write_row(tuple(row.values()))
    print(f"  loaded gold.{name:<18} {table.num_rows:>6} rows")


def check(cur: psycopg.Cursor) -> bool:
    actual = {}
    for t in TABLES:
        cur.execute(f"select count(*) from gold.{t}")
        actual[f"{t} rows"] = cur.fetchone()[0]
    cur.execute("""
        select sum(gross_revenue) filter (where status <> 'Cancelled'),
               sum(gross_revenue) filter (where status = 'Returned')
        from gold.fact_sales""")
    actual["gross revenue (excl. Cancelled)"], actual["returned revenue"] = cur.fetchone()
    cur.execute("select sum(reached_purchase) from gold.fact_web_sessions")
    actual["purchases"] = cur.fetchone()[0]

    ok = True
    print("\nChecks against the pipeline's reconciled numbers:")
    for k, want in EXPECTED.items():
        got = actual[k]
        good = float(got) == float(want)
        ok &= good
        print(f"  {'OK  ' if good else 'FAIL'} {k:<34} expected {want:>14,.2f}   got {float(got):>14,.2f}")
    return ok


def main() -> None:
    missing = [k for k in REQUIRED if not os.getenv(k)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}  (file: {PROJECT / '.env'})")
    if not GOLD.exists():
        sys.exit(f"Gold folder not found: {GOLD.resolve()}  (set GOLD_PATH in .env)")
    print(f"Connecting to {os.getenv('PGHOST')} as {os.getenv('PGUSER')}")
    print(f"Reading Delta tables from {GOLD}")
    with psycopg.connect() as conn:  # reads PGHOST, PGUSER, ... from the environment
        with conn.cursor() as cur:
            cur.execute("create schema if not exists gold")
            for name, pk in TABLES.items():
                load_table(cur, name, pk)
        conn.commit()
        with conn.cursor() as cur:
            ok = check(cur)
    print("\nAll good: Gold is in Postgres." if ok else "\nSome checks failed: see FAIL lines above.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
