"""Crane Ops API: REST interface to real overhead crane telemetry.

Read endpoints are open. Write endpoints need the header  X-API-Key.
Interactive documentation: /docs (Swagger UI) and /redoc.
"""
import os
import secrets
from datetime import datetime
from typing import Literal, Optional

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status

from .db import get_conn, sql_file
from .schemas import Crane, Event, EventIn, Page, TelemetryBatch, TestCycle, Transport

app = FastAPI(
    title="Crane Ops API",
    version="1.0.0",
    description="Transports, sway, torque and load spectrum KPIs computed in PostgreSQL "
                "from real telemetry of the Ilmatar overhead crane (Aalto University, CC BY 4.0 dataset).",
)

TELEMETRY_COLUMNS = [
    "ts", "cycle_id", "alarm", "bridge_speed_pct", "trolley_speed_pct", "hoist_speed_pct",
    "bridge_pos_m", "trolley_pos_m", "hoist_pos_m", "bridge_rope_angle_rad", "trolley_rope_angle_rad",
    "bridge_torque", "trolley_torque", "hoist_torque", "load_tare_t",
]


def require_api_key(x_api_key: Optional[str] = Header(default=None)):
    expected = os.environ.get("CRANE_API_KEY", "devkey")
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing or invalid X-API-Key header")


def crane_or_404(conn, crane_id: str) -> dict:
    row = conn.execute("SELECT * FROM cranes WHERE crane_id = %s", (crane_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"crane '{crane_id}' not found")
    return row


# Health and master data

@app.get("/v1/health", tags=["system"])
def health(conn=Depends(get_conn)):
    n = conn.execute("SELECT count(*) AS n FROM telemetry").fetchone()["n"]
    return {"status": "ok", "telemetry_samples": n}


@app.get("/v1/cranes", response_model=list[Crane], tags=["cranes"])
def list_cranes(conn=Depends(get_conn)):
    return conn.execute("SELECT * FROM cranes ORDER BY crane_id").fetchall()


@app.get("/v1/cranes/{crane_id}", response_model=Crane, tags=["cranes"])
def get_crane(crane_id: str, conn=Depends(get_conn)):
    return crane_or_404(conn, crane_id)


@app.get("/v1/cranes/{crane_id}/cycles", response_model=list[TestCycle], tags=["cranes"])
def list_cycles(crane_id: str, conn=Depends(get_conn)):
    crane_or_404(conn, crane_id)
    return conn.execute("SELECT * FROM test_cycles WHERE crane_id = %s ORDER BY cycle_id",
                        (crane_id,)).fetchall()


# Transports (events detected in SQL from raw telemetry)

@app.get("/v1/cranes/{crane_id}/transports", response_model=Page, tags=["transports"])
def list_transports(
    crane_id: str,
    cycle_id: Optional[int] = None,
    direction: Optional[Literal["AB", "BA"]] = None,
    sway_control: Optional[bool] = None,
    valid_only: bool = True,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
):
    crane_or_404(conn, crane_id)
    where = ["crane_id = %(crane_id)s"]
    params = {"crane_id": crane_id, "limit": limit, "offset": offset}
    for col, val in (("cycle_id", cycle_id), ("direction", direction), ("sway_control", sway_control)):
        if val is not None:
            where.append(f"{col} = %({col})s")
            params[col] = val
    if valid_only:
        where.append("is_valid")
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT count(*) AS n FROM transports WHERE {clause}", params).fetchone()["n"]
    items = conn.execute(
        f"SELECT * FROM transports WHERE {clause} ORDER BY transport_id LIMIT %(limit)s OFFSET %(offset)s",
        params).fetchall()
    return {"total": total, "limit": limit, "offset": offset,
            "items": [Transport.model_validate(i) for i in items]}


@app.get("/v1/cranes/{crane_id}/transports/{transport_id}", response_model=Transport, tags=["transports"])
def get_transport(crane_id: str, transport_id: int, conn=Depends(get_conn)):
    row = conn.execute("SELECT * FROM transports WHERE crane_id = %s AND transport_id = %s",
                       (crane_id, transport_id)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"transport {transport_id} not found for '{crane_id}'")
    return row


# Raw telemetry

@app.get("/v1/cranes/{crane_id}/telemetry", tags=["telemetry"])
def read_telemetry(
    crane_id: str,
    start: datetime,
    end: datetime,
    limit: int = Query(1000, ge=1, le=5000),
    conn=Depends(get_conn),
):
    if end <= start:
        raise HTTPException(422, "'end' must be after 'start'")
    crane_or_404(conn, crane_id)
    rows = conn.execute(
        "SELECT * FROM telemetry WHERE crane_id = %s AND ts >= %s AND ts < %s ORDER BY ts LIMIT %s",
        (crane_id, start, end, limit)).fetchall()
    return {"count": len(rows), "samples": rows}


@app.post("/v1/cranes/{crane_id}/telemetry", status_code=status.HTTP_201_CREATED,
          dependencies=[Depends(require_api_key)], tags=["telemetry"])
def ingest_telemetry(crane_id: str, batch: TelemetryBatch, conn=Depends(get_conn)):
    """Ingest a batch of samples (e.g. from an edge gateway). All or nothing:
    one duplicate timestamp rejects the whole batch with 409."""
    crane_or_404(conn, crane_id)
    rows = [[crane_id] + [getattr(s, c) for c in TELEMETRY_COLUMNS] for s in batch.samples]
    placeholders = ", ".join(["%s"] * (len(TELEMETRY_COLUMNS) + 1))
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.executemany(
                    f"INSERT INTO telemetry (crane_id, {', '.join(TELEMETRY_COLUMNS)}) VALUES ({placeholders})",
                    rows)
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "batch contains a timestamp that already exists for this crane; nothing was inserted")
    except psycopg.errors.ForeignKeyViolation:
        raise HTTPException(422, "unknown cycle_id in batch; nothing was inserted")
    except psycopg.errors.CheckViolation as exc:
        raise HTTPException(422, f"value outside allowed range: {exc.diag.constraint_name}")
    conn.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY transports")
    return {"inserted": len(rows)}


# Events (faults, inspections, notes)

@app.post("/v1/cranes/{crane_id}/events", response_model=Event, status_code=status.HTTP_201_CREATED,
          dependencies=[Depends(require_api_key)], tags=["events"])
def create_event(crane_id: str, event: EventIn, response: Response, conn=Depends(get_conn)):
    crane_or_404(conn, crane_id)
    row = conn.execute(
        "INSERT INTO crane_events (crane_id, ts, event_type, severity, description)"
        " VALUES (%s, %s, %s, %s, %s) RETURNING *",
        (crane_id, event.ts, event.event_type, event.severity, event.description)).fetchone()
    response.headers["Location"] = f"/v1/cranes/{crane_id}/events/{row['event_id']}"
    return row


@app.get("/v1/cranes/{crane_id}/events", response_model=list[Event], tags=["events"])
def list_events(crane_id: str,
                event_type: Optional[Literal["fault", "inspection", "maintenance", "overload", "note"]] = None,
                conn=Depends(get_conn)):
    crane_or_404(conn, crane_id)
    return conn.execute(
        "SELECT * FROM crane_events WHERE crane_id = %s AND (%s::text IS NULL OR event_type = %s)"
        " ORDER BY ts DESC", (crane_id, event_type, event_type)).fetchall()


@app.get("/v1/cranes/{crane_id}/events/{event_id}", response_model=Event, tags=["events"])
def get_event(crane_id: str, event_id: int, conn=Depends(get_conn)):
    row = conn.execute("SELECT * FROM crane_events WHERE crane_id = %s AND event_id = %s",
                       (crane_id, event_id)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"event {event_id} not found")
    return row


# KPIs: each endpoint runs one of the showcase queries in /sql

@app.get("/v1/kpi/sway_comparison", tags=["kpi"])
def kpi_sway(conn=Depends(get_conn)):
    """Anti sway control on vs off, per load (sql/02_sway_comparison.sql)."""
    return conn.execute(sql_file("02_sway_comparison.sql")).fetchall()


@app.get("/v1/kpi/hoist_torque_vs_load", tags=["kpi"])
def kpi_torque(conn=Depends(get_conn)):
    """Hoist torque per load with a linear fit done in SQL (sql/03_hoist_torque_vs_load.sql)."""
    return conn.execute(sql_file("03_hoist_torque_vs_load.sql")).fetchall()


@app.get("/v1/kpi/dwell_time", tags=["kpi"])
def kpi_dwell(conn=Depends(get_conn)):
    """Median waiting time at the stations per cycle (sql/04_station_dwell_time.sql)."""
    return conn.execute(sql_file("04_station_dwell_time.sql")).fetchall()


@app.get("/v1/cranes/{crane_id}/load_spectrum", tags=["kpi"])
def kpi_load_spectrum(crane_id: str, conn=Depends(get_conn)):
    """Load spectrum factor km and class (sql/05_load_spectrum.sql)."""
    crane_or_404(conn, crane_id)
    row = conn.execute(f"SELECT * FROM ({sql_file('05_load_spectrum.sql')}) q WHERE crane_id = %s",
                       (crane_id,)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no valid transports for this crane yet")
    return row


@app.get("/v1/kpi/alarm_episodes", tags=["kpi"])
def kpi_alarms(conn=Depends(get_conn)):
    """Alarm episodes per cycle (sql/06_alarm_episodes.sql)."""
    return conn.execute(sql_file("06_alarm_episodes.sql")).fetchall()


@app.get("/v1/data_quality/position_jumps", tags=["data quality"])
def dq_jumps(conn=Depends(get_conn)):
    """Physically impossible position jumps (sql/07_data_quality.sql)."""
    return conn.execute(sql_file("07_data_quality.sql")).fetchall()
