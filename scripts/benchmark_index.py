"""Benchmark the transport detection query (sql/01_transports.sql).

Three variants, each run 5 times, median of the EXPLAIN ANALYZE execution time:

  1. naive join   : JOIN telemetry ON ts BETWEEN start AND end   (scripts/benchmark/transports_naive_join.sql)
                    Postgres picks a merge join on crane_id and filters every
                    transport against every sample.
  2. LATERAL, no index : the final query against an unindexed copy of telemetry
  3. LATERAL + index   : the final query using the (crane_id, ts) primary key index
  4. same as 3 with JIT compilation on (Postgres default), to show why schema.sql turns JIT off

Variants 1 to 3 run with JIT off so only the query plan differs.

The detection result (number of transports) is checked to be identical for all variants.
"""
import os
import re
import statistics
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DSN = os.environ.get("DATABASE_URL", "postgresql://postgres@localhost:5432/crane_ops")
RUNS = 5
END = "JOIN test_cycles c USING (cycle_id)"


def select_body(sql_file: Path, table: str = "telemetry") -> str:
    sql = sql_file.read_text()
    body = sql.split("CREATE MATERIALIZED VIEW transports AS", 1)[1].split(END + ";", 1)[0] + END
    return re.sub(r"\btelemetry\b", table, body)


def median_ms(cur, query: str) -> float:
    times = []
    for _ in range(RUNS):
        cur.execute("EXPLAIN (ANALYZE, FORMAT JSON) " + query)
        times.append(cur.fetchone()[0][0]["Execution Time"])
    return statistics.median(times)


def count(cur, query: str) -> int:
    cur.execute(f"SELECT count(*) FROM ({query}) q")
    return cur.fetchone()[0]


def main():
    final = ROOT / "sql" / "01_transports.sql"
    naive = ROOT / "scripts" / "benchmark" / "transports_naive_join.sql"
    variants = {
        "naive BETWEEN join (with index)": select_body(naive),
        "LATERAL join, no index": select_body(final, "telemetry_noindex"),
        "LATERAL join + (crane_id, ts) index": select_body(final),
        "same, JIT on (Postgres default)": select_body(final),
    }
    with psycopg.connect(DSN, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS telemetry_noindex")
        cur.execute("CREATE TABLE telemetry_noindex AS SELECT * FROM telemetry")
        cur.execute("ANALYZE telemetry")
        cur.execute("ANALYZE telemetry_noindex")
        results = {}
        for name, q in variants.items():
            cur.execute("SET jit TO " + ("on" if "JIT on" in name else "off"))
            results[name] = (median_ms(cur, q), count(cur, q))
        cur.execute("DROP TABLE telemetry_noindex")

    counts = {n for _, n in results.values()}
    assert len(counts) == 1, f"variants disagree on transport count: {results}"
    best = results["LATERAL join + (crane_id, ts) index"][0]
    print(f"{'variant':40s} {'median ms':>10s} {'vs best':>8s}")
    for name, (ms, _) in results.items():
        print(f"{name:40s} {ms:10.1f} {ms / best:7.1f}x")
    print(f"all variants detect {counts.pop()} transports")


if __name__ == "__main__":
    main()
