"""Test setup: build a fresh test database from the real dataset once per test session."""
import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parent.parent
ADMIN_DSN = os.environ.get("ADMIN_DATABASE_URL", "postgresql://postgres@localhost:5432/postgres")
TEST_DB = "crane_ops_test"


def test_dsn() -> str:
    base, _, query = ADMIN_DSN.partition("?")
    base = base.rsplit("/", 1)[0] + "/" + TEST_DB
    return base + ("?" + query if query else "")


@pytest.fixture(scope="session", autouse=True)
def database():
    with psycopg.connect(ADMIN_DSN, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    env = {**os.environ, "DATABASE_URL": test_dsn()}
    subprocess.run([sys.executable, str(ROOT / "db" / "load_data.py")], env=env, check=True)
    os.environ["DATABASE_URL"] = test_dsn()
    os.environ["CRANE_API_KEY"] = "testkey"
    yield


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    return TestClient(app)


AUTH = {"X-API-Key": "testkey"}
