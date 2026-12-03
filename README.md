# Crane Ops API

**SQL analytics and a REST API on real overhead crane telemetry.**

Raw PLC signals from a real 3.2 t Konecranes overhead crane go into PostgreSQL. SQL turns them into
business events (transports between two load stations), engineering KPIs (sway, hoist torque,
load spectrum) and data quality checks. A FastAPI service exposes everything over a documented REST API
that a dashboard, an MES or any other system can call.

```
 crane PLC log (4 Hz, 31,303 samples)
          │  COPY
          ▼
 PostgreSQL ── telemetry ──► transports (materialized view, gaps and islands)
          │                 └► KPI queries in /sql (window functions, regression, FILTER)
          ▼
 FastAPI /v1/...  ──►  Swagger UI, dashboards, other systems
```

## The data (real, not generated)

| | |
|---|---|
| Crane | "Ilmatar", Konecranes CXT, Siemens PLC, 3.2 t rated capacity, serial K16052 |
| Location | Aalto University Industrial Internet Campus, Espoo, Finland |
| Test | Load driven along an L shaped path between station A and station B, 5 repetitions per cycle |
| Cycles | 8: loads of 0, 120, 500 and 1000 kg, each with anti sway control on and off |
| Signals | bridge, trolley and hoist speed, position and motor torque, rope angles, load cell, alarm bit |
| Size | 31,303 samples at 4 Hz (250 ms), about 2 hours of crane operation |
| Source | Ala-Laurinaho, R. and Keski-Heikkilä, T. (2022). *Driving Smart Crane with Various Loads*. Zenodo. https://zenodo.org/records/6907569 |
| Licence | CC BY 4.0 (see `data/LICENCE_dataset.txt`) |

Notes on the raw data, kept as logged:
* Timestamps are in the year 2103. The crane PLC clock was set wrong during the test; time differences are correct.
* Speeds are in percent of nominal. The unit of the motor torque signals is not documented, so torque is reported as the raw PLC value.

## What the SQL finds

All numbers below come from `docs/results.md`, which `scripts/run_queries.py` regenerates from the database.

**1. Transport detection from raw signals** (`sql/01_transports.sql`)
Each sample is labelled with its station from bridge and trolley position. Consecutive samples at the same station
are collapsed into visits with the row_number difference technique (gaps and islands), and `LEAD()` turns
consecutive visits into transports. Result: **84 transports**, exactly 10 per cycle, or 12 where the operator drove a sixth repetition.

**2. Anti sway control works for every load** (`sql/02_sway_comparison.sql`)

| Load | Max sway, control on | Max sway, control off | Reduction |
|---|---|---|---|
| 0 kg | 0.037 rad | 0.103 rad | 64 % |
| 120 kg | 0.062 rad | 0.105 rad | 40 % |
| 500 kg | 0.059 rad | 0.115 rad | 48 % |
| 1000 kg | 0.065 rad | 0.114 rad | 43 % |

**3. The real time saving is at the stations, not during travel** (`sql/04_station_dwell_time.sql`)
Travel times are similar with and without sway control, except for one slow 500 kg cycle. But the median time the load waits at a
station before the next transport roughly halves for heavy loads: 74.0 s to 37.3 s at 500 kg and 70.6 s to 34.8 s at 1000 kg.
Without sway control the operator has to wait for the load to stop swinging before setting it down.

**4. Hoist torque is linear in load** (`sql/03_hoist_torque_vs_load.sql`)
A least squares fit done inside PostgreSQL with `regr_slope`, `regr_intercept` and `regr_r2` gives
torque = 52.3 + 0.257 × load (kg), with R² = 0.89 over 993 steady hoisting samples. The intercept is the empty hook block and ropes.

**5. Load spectrum** (`sql/05_load_spectrum.sql`)
km = Σ (Pᵢ / P_max)³ · tᵢ / T over all valid transports gives km = 0.0048, spectrum class L1 (light).
That makes sense for a test session that never exceeded a third of the rated capacity.

**6. Alarm behaviour** (`sql/06_alarm_episodes.sql`)
The alarm bit switches on in short pulses (0.25 to 0.75 s), between 1.6 and 21.6 times per minute depending on the cycle.
It shows no consistent link to sway control or load, and the dataset does not document what this alarm means.
This is reported as an open question, not as a conclusion.

**7. Data quality** (`sql/07_data_quality.sql`)
Position derivatives between consecutive samples reveal two impossible jumps in cycle 8 (23 and 26 m/s).
They create one fake 1.75 s transport, which is flagged `is_valid = false` and excluded from all KPIs.

## Performance: measured, not assumed

`scripts/benchmark_index.py` runs the transport detection 5 times per variant (median, EXPLAIN ANALYZE).
Times vary by a few percent between runs; these are from the latest run.

| Variant | Median time |
|---|---|
| Naive join `ON ts BETWEEN start AND end` | 544 ms |
| LATERAL join, no index | 323 ms |
| **LATERAL join + (crane_id, ts) index** | **49 ms** |
| Same query with JIT on (PostgreSQL default) | 620 ms |

Two findings from reading the query plans:
* With the naive join the planner chose a merge join on crane_id and then checked the time window for
  every transport against every sample, so the index was never used. Rewriting it as `CROSS JOIN LATERAL`
  turns it into one index range scan per transport: **about 11 × faster** (10 to 11 × across repeated runs).
* PostgreSQL's JIT compiler spent about 700 ms compiling a query that runs in 50 ms. JIT is switched off
  for this database in `db/schema.sql`, with the measurement as the reason.

All variants detect the same 84 transports; the benchmark asserts this.

## REST API

Interactive documentation at `/docs` once the server runs. Read endpoints are open; write endpoints need the
header `X-API-Key`.

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/v1/health` | status and sample count |
| GET | `/v1/cranes`, `/v1/cranes/{id}` | crane master data |
| GET | `/v1/cranes/{id}/cycles` | the 8 test cycles |
| GET | `/v1/cranes/{id}/transports` | filter by cycle, direction, sway control; pagination with limit and offset |
| GET | `/v1/cranes/{id}/transports/{transport_id}` | one transport |
| GET | `/v1/cranes/{id}/telemetry?start=&end=` | raw samples in a time window |
| POST | `/v1/cranes/{id}/telemetry` | ingest a batch of up to 5000 samples, all or nothing |
| POST, GET | `/v1/cranes/{id}/events` | log and list faults, inspections, maintenance |
| GET | `/v1/kpi/sway_comparison` | query 02 |
| GET | `/v1/kpi/hoist_torque_vs_load` | query 03 |
| GET | `/v1/kpi/dwell_time` | query 04 |
| GET | `/v1/cranes/{id}/load_spectrum` | query 05 |
| GET | `/v1/kpi/alarm_episodes` | query 06 |
| GET | `/v1/data_quality/position_jumps` | query 07 |

Design choices:
* **Status codes mean something.** 201 for created (with a Location header for events), 401 for a missing or wrong key,
  404 for unknown cranes or transports, 409 when a batch contains a timestamp that already exists,
  422 for invalid input (speed outside ±150 %, timestamp without timezone, unknown cycle, end before start).
* **Validation in two layers.** Pydantic rejects bad input before SQL runs; CHECK, UNIQUE and FOREIGN KEY constraints
  in the database are the final guard, and their errors are translated into clean 409 and 422 responses.
* **Batch ingest is a transaction.** One duplicate sample rejects the whole batch, and a test proves nothing was written.
* **One source of truth.** KPI endpoints execute the same `.sql` files that are documented above, so the API and the analysis can never drift apart.

Example call:

```
GET /v1/cranes/ilmatar/transports?cycle_id=6&limit=1
```

```json
{
  "total": 10, "limit": 1, "offset": 0,
  "items": [{
    "transport_id": 55, "cycle_id": 6, "load_kg": 500, "sway_control": false,
    "direction": "AB", "duration_s": 161.0, "max_sway_rad": 0.1196,
    "arrival_sway_rad": 0.0699, "mean_load_t": 0.392, "is_valid": true
  }]
}
```

## Tests

20 pytest tests run against a fresh database built from the real data: every endpoint, every error code,
the all or nothing batch behaviour, and the engineering results themselves (anti sway reduces sway for every load,
torque rises with load, the data quality check finds the glitch). GitHub Actions runs them on every push.

## Run it

Requirements: Python 3.11 or newer and PostgreSQL 16 running locally.

1. Create the database (in psql or pgAdmin):

```
CREATE DATABASE crane_ops;
```

2. Tell the code where the database is. Replace `yourpassword` with your postgres password.

Windows PowerShell:

```
$env:DATABASE_URL = "postgresql://postgres:yourpassword@localhost:5432/crane_ops"
$env:ADMIN_DATABASE_URL = "postgresql://postgres:yourpassword@localhost:5432/postgres"
```

Linux or macOS:

```
export DATABASE_URL="postgresql://postgres:yourpassword@localhost:5432/crane_ops"
export ADMIN_DATABASE_URL="postgresql://postgres:yourpassword@localhost:5432/postgres"
```

3. Install, load the real data and start the API:

```
pip install -r requirements.txt
python db/load_data.py
uvicorn app.main:app
```

Then open http://localhost:8000/docs. The API key for write endpoints is `devkey`
(change it by setting the environment variable `CRANE_API_KEY`).

4. Optional:

```
python scripts/run_queries.py        # regenerate docs/results.md
python scripts/benchmark_index.py    # regenerate the performance table
python -m pytest                     # builds a separate test database crane_ops_test
```

## Repository layout

```
data/        real dataset (CC BY 4.0) and cycle definitions
db/          schema.sql and the loader (COPY based bulk load)
sql/         01 transport detection, 02 to 07 showcase queries
app/         FastAPI application
tests/       pytest suite
scripts/     result generator and benchmark
docs/        generated query results
```

## Limitations

* One crane, one test session, one operator. The results describe this session, not crane behaviour in general.
* The station zones for A and B are set from the observed stop positions of this route.
* The load spectrum covers about one hour of transport time; a real lifetime assessment needs months of operation.

## Next steps

* Build a small dashboard on top of the API that shows the sway KPIs and lets an operator log faults.
* Add a simulated fleet extension, clearly labelled, that replays these real cycles over a year to track design life usage.

## Credits

Dataset: Riku Ala-Laurinaho and Tuomas Keski-Heikkilä, Aalto University, funded by Business Finland
(grant 3508/31/2019) and ITEA 3 MACHINAIDE. Crane platform described in https://doi.org/10.1109/WF-IoT.2018.8355217.
Code: Romikumar Kukadiya, MIT licence.
