"""Database connection: Supabase Postgres, settings from the PG* values in .env."""
import psycopg

from . import config  # noqa: F401  (loads .env)


def connect(**kwargs) -> psycopg.Connection:
    return psycopg.connect(**kwargs)  # libpq reads PGHOST, PGUSER, PGPASSWORD, ... from the environment


def to_vector(values) -> str:
    """pgvector accepts a vector written as text: '[0.12,-0.03,...]'."""
    return "[" + ",".join(f"{float(v):.6f}" for v in values) + "]"
