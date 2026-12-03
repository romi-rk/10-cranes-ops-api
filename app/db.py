"""Database access: one connection per request, SQL files reused as the single source of truth."""
import os
from functools import lru_cache
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def dsn() -> str:
    return os.environ.get("DATABASE_URL", "postgresql://postgres@localhost:5432/crane_ops")


def get_conn():
    """FastAPI dependency: yields a connection, commits on success, rolls back on error."""
    with psycopg.connect(dsn(), row_factory=dict_row) as conn:
        yield conn


@lru_cache
def sql_file(name: str) -> str:
    """Return a showcase query from the sql folder without its trailing semicolon,
    so it can be wrapped as a subquery and filtered with parameters."""
    return (SQL_DIR / name).read_text().strip().rstrip(";")
