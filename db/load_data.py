"""Load the real Ilmatar crane dataset into PostgreSQL.

Usage:
    python db/load_data.py            (uses DATABASE_URL, default local postgres)

Steps:
    1. create the schema (db/schema.sql)
    2. insert crane metadata and the 8 test cycles from cycle_parameters.txt
    3. bulk load all telemetry samples from data/combined_csv.csv with COPY
    4. build the analytics layer (sql/01_transports.sql)
"""
import csv
import os
import re
import sys
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DSN = os.environ.get("DATABASE_URL", "postgresql://postgres@localhost:5432/crane_ops")

CRANE = {
    "crane_id": "ilmatar",
    "name": "Ilmatar",
    "manufacturer": "Konecranes",
    "model": "CXT (smart features, Siemens PLC)",
    "serial_no": "K16052",
    "rated_capacity_kg": 3200,
    "location": "Aalto University Industrial Internet Campus, Espoo, Finland",
}

# Column mapping: CSV header from the crane log  ->  telemetry column
COLUMNS = {
    "Date": "ts",
    "Cycle": "cycle_id",
    "Alarm": "alarm",
    "BridgeSpeedFeedback": "bridge_speed_pct",
    "TrolleySpeedFeedback": "trolley_speed_pct",
    "HoistSpeedFeedback": "hoist_speed_pct",
    "BridgePosition": "bridge_pos_m",
    "TrolleyPosition": "trolley_pos_m",
    "HoistPosition": "hoist_pos_m",
    "BridgeRopeAngle": "bridge_rope_angle_rad",
    "TrolleyRopeAngle": "trolley_rope_angle_rad",
    "BridgeMotorTorque": "bridge_torque",
    "TrolleyMotorTorque": "trolley_torque",
    "HoistMotorTorque": "hoist_torque",
    "LoadTare": "load_tare_t",
}


def parse_cycles(path: Path):
    """Parse lines like 'Cycle5: load: 500kg, sway control: on'."""
    pattern = re.compile(r"Cycle(\d+):\s*load:\s*(\d+)kg,\s*sway control:\s*(on|off)", re.I)
    cycles = []
    for match in pattern.finditer(path.read_text(encoding="utf-8")):
        cid, load, sway = int(match[1]), int(match[2]), match[3].lower() == "on"
        cycles.append((cid, CRANE["crane_id"], load, sway,
                       f"L path A to B, 5 repetitions, {load} kg, anti sway {'on' if sway else 'off'}"))
    if len(cycles) != 8:
        sys.exit(f"expected 8 cycles, parsed {len(cycles)}")
    return cycles


def main():
    with psycopg.connect(DSN, autocommit=False) as conn, conn.cursor() as cur:
        cur.execute((ROOT / "db" / "schema.sql").read_text())
        cur.execute(
            "INSERT INTO cranes VALUES (%(crane_id)s, %(name)s, %(manufacturer)s, %(model)s,"
            " %(serial_no)s, %(rated_capacity_kg)s, %(location)s)", CRANE)
        cur.executemany("INSERT INTO test_cycles VALUES (%s, %s, %s, %s, %s)",
                        parse_cycles(DATA / "cycle_parameters.txt"))

        cols = ["crane_id"] + list(COLUMNS.values())
        rows = 0
        with open(DATA / "combined_csv.csv", newline="", encoding="utf-8-sig") as fh, \
                cur.copy(f"COPY telemetry ({', '.join(cols)}) FROM STDIN") as copy:
            for rec in csv.DictReader(fh):
                values = [CRANE["crane_id"]]
                for src, dst in COLUMNS.items():
                    v = rec[src]
                    if dst == "alarm":
                        v = v == "1"
                    elif dst == "cycle_id":
                        v = int(v)
                    elif dst != "ts":
                        v = float(v)
                    values.append(v)
                copy.write_row(values)
                rows += 1

        cur.execute((ROOT / "sql" / "01_transports.sql").read_text())
        conn.commit()
        cur.execute("SELECT count(*) FROM transports")
        print(f"loaded {rows} telemetry samples, detected {cur.fetchone()[0]} transports")


if __name__ == "__main__":
    main()
