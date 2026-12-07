"""Safety check for SQL written by the AI: read-only queries on the gold schema only.

Two layers of protection:
1. check_sql() parses the query with a real SQL parser (sqlglot) and rejects anything that is not
   a single SELECT reading only gold.* tables (or CTEs defined inside the query).
2. run_readonly() executes inside a READ ONLY transaction with a time limit, so even a query that
   slipped through could not change data or run forever.
"""
from decimal import Decimal

import sqlglot
from sqlglot import exp

from .db import connect

MAX_ROWS = 200
TIMEOUT_MS = 10_000
ALLOWED_TABLES = {"dim_customer", "dim_date", "dim_product", "fact_sales", "fact_web_sessions"}
BLOCKED_FUNCTIONS = {"pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "dblink",
                     "set_config", "lo_import", "lo_export", "pg_terminate_backend", "pg_cancel_backend"}
WRITE_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
               exp.Command, exp.TruncateTable, exp.Grant, exp.Copy, exp.Set, exp.Into)


class UnsafeSQL(ValueError):
    pass


def check_sql(sql: str) -> str:
    """Return the query if it is safe, or raise UnsafeSQL explaining what is wrong."""
    query = sql.strip().rstrip(";").strip()
    try:
        statements = [s for s in sqlglot.parse(query, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise UnsafeSQL(f"Could not parse the SQL: {str(e).splitlines()[0]}")
    if len(statements) != 1:
        raise UnsafeSQL("Only one statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise UnsafeSQL("Only SELECT queries are allowed.")
    for node in tree.walk():
        if isinstance(node, WRITE_NODES):
            raise UnsafeSQL(f"'{node.key.upper()}' is not allowed: queries must only read data.")
        if isinstance(node, (exp.Anonymous, exp.Func)):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in BLOCKED_FUNCTIONS:
                raise UnsafeSQL(f"The function '{name}' is not allowed.")
    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name, schema = table.name.lower(), (table.db or "").lower()
        if not schema and name in ctes:
            continue
        if schema != "gold" or name not in ALLOWED_TABLES:
            shown = f"{schema}.{name}" if schema else name
            raise UnsafeSQL(f"Table '{shown}' is not allowed. Use gold.{', gold.'.join(sorted(ALLOWED_TABLES))}.")
    return query


def run_readonly(sql: str, conn=None) -> dict:
    """Check and run a query. Returns columns, rows (max 200) and whether rows were cut off."""
    query = check_sql(sql)
    own = conn is None
    conn = conn or connect()
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
            cur = conn.execute(f"SELECT * FROM ({query}) AS q LIMIT {MAX_ROWS + 1}")
            columns = [d.name for d in cur.description]
            rows = cur.fetchall()
    finally:
        if own:
            conn.close()
    truncated = len(rows) > MAX_ROWS
    rows = [[float(v) if isinstance(v, Decimal) else v for v in r] for r in rows[:MAX_ROWS]]
    return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated}
