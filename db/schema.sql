/* Crane Ops API: database schema (PostgreSQL 16)
   Real telemetry from the Ilmatar overhead crane (Aalto University, Konecranes CXT, 3.2 t).
   Units follow the crane PLC log: positions in m, rope angles in rad,
   speeds in percent of nominal (range about +/-100 in the log),
   motor torques as raw PLC values (unit not documented in the dataset),
   load_tare in tonnes. */

/* Database settings
   timezone UTC : store and return all timestamps in UTC
   jit off      : measured in scripts/benchmark_index.py, JIT compilation cost about 700 ms
                  on the transport detection query that itself runs in about 50 ms.
                  For short analytical queries on this data size JIT only adds latency. */
DO $$ BEGIN
    EXECUTE format('ALTER DATABASE %I SET timezone TO ''UTC''', current_database());
    EXECUTE format('ALTER DATABASE %I SET jit TO off', current_database());
END $$;
SET timezone TO 'UTC';
SET jit TO off;

DROP MATERIALIZED VIEW IF EXISTS transports CASCADE;
DROP TABLE IF EXISTS crane_events, telemetry, test_cycles, cranes CASCADE;

CREATE TABLE cranes (
    crane_id            text PRIMARY KEY,
    name                text NOT NULL,
    manufacturer        text NOT NULL,
    model               text NOT NULL,
    serial_no           text UNIQUE,
    rated_capacity_kg   integer NOT NULL CHECK (rated_capacity_kg > 0),
    location            text
);

CREATE TABLE test_cycles (
    cycle_id        integer PRIMARY KEY,
    crane_id        text NOT NULL REFERENCES cranes(crane_id),
    load_kg         integer NOT NULL CHECK (load_kg >= 0),
    sway_control    boolean NOT NULL,
    description     text,
    UNIQUE (crane_id, load_kg, sway_control)
);

CREATE TABLE telemetry (
    crane_id                text NOT NULL REFERENCES cranes(crane_id),
    ts                      timestamptz NOT NULL,
    cycle_id                integer REFERENCES test_cycles(cycle_id),
    alarm                   boolean NOT NULL DEFAULT false,
    bridge_speed_pct        real CHECK (bridge_speed_pct BETWEEN -150 AND 150),
    trolley_speed_pct       real CHECK (trolley_speed_pct BETWEEN -150 AND 150),
    hoist_speed_pct         real CHECK (hoist_speed_pct BETWEEN -150 AND 150),
    bridge_pos_m            real,
    trolley_pos_m           real,
    hoist_pos_m             real,
    bridge_rope_angle_rad   real,
    trolley_rope_angle_rad  real,
    bridge_torque       real,
    trolley_torque      real,
    hoist_torque        real,
    load_tare_t             real,
    PRIMARY KEY (crane_id, ts)   /* one sample per crane per timestamp; duplicates are rejected */
);

/* Operator or maintenance events written through the API (faults, inspections, notes). */
CREATE TABLE crane_events (
    event_id    bigserial PRIMARY KEY,
    crane_id    text NOT NULL REFERENCES cranes(crane_id),
    ts          timestamptz NOT NULL,
    event_type  text NOT NULL CHECK (event_type IN ('fault', 'inspection', 'maintenance', 'overload', 'note')),
    severity    smallint NOT NULL DEFAULT 1 CHECK (severity BETWEEN 1 AND 5),
    description text NOT NULL CHECK (length(description) BETWEEN 3 AND 500),
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX crane_events_crane_ts ON crane_events (crane_id, ts DESC);
