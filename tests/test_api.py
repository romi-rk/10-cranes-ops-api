"""API tests: happy paths, every error status code, and the engineering results on real data."""
from tests.conftest import AUTH


# Read endpoints

def test_health_reports_real_sample_count(client):
    r = client.get("/v1/health")
    assert r.status_code == 200
    assert r.json()["telemetry_samples"] == 31303


def test_crane_metadata(client):
    r = client.get("/v1/cranes/ilmatar")
    assert r.status_code == 200
    assert r.json()["rated_capacity_kg"] == 3200


def test_unknown_crane_is_404(client):
    assert client.get("/v1/cranes/nope").status_code == 404
    assert client.get("/v1/cranes/nope/transports").status_code == 404


def test_eight_test_cycles(client):
    cycles = client.get("/v1/cranes/ilmatar/cycles").json()
    assert [c["load_kg"] for c in cycles] == [0, 0, 120, 120, 500, 500, 1000, 1000]


def test_transport_detection_counts(client):
    r = client.get("/v1/cranes/ilmatar/transports", params={"valid_only": False, "limit": 500})
    body = r.json()
    assert body["total"] == 84
    assert sum(not t["is_valid"] for t in body["items"]) == 1
    assert client.get("/v1/cranes/ilmatar/transports").json()["total"] == 83


def test_transport_filters_and_pagination(client):
    r = client.get("/v1/cranes/ilmatar/transports",
                   params={"cycle_id": 7, "direction": "AB", "limit": 2, "offset": 1})
    body = r.json()
    assert body["total"] == 5
    assert len(body["items"]) == 2
    assert all(t["cycle_id"] == 7 and t["direction"] == "AB" for t in body["items"])


def test_invalid_query_parameters_are_422(client):
    assert client.get("/v1/cranes/ilmatar/transports", params={"direction": "XY"}).status_code == 422
    assert client.get("/v1/cranes/ilmatar/transports", params={"limit": 0}).status_code == 422


def test_single_transport_and_404(client):
    assert client.get("/v1/cranes/ilmatar/transports/1").status_code == 200
    assert client.get("/v1/cranes/ilmatar/transports/99999").status_code == 404


def test_telemetry_time_window(client):
    r = client.get("/v1/cranes/ilmatar/telemetry",
                   params={"start": "2103-09-03T15:27:13Z", "end": "2103-09-03T15:27:23Z"})
    assert r.status_code == 200
    assert r.json()["count"] == 40          # 10 s at 4 Hz


def test_telemetry_window_end_before_start_is_422(client):
    r = client.get("/v1/cranes/ilmatar/telemetry",
                   params={"start": "2103-09-03T16:00:00Z", "end": "2103-09-03T15:00:00Z"})
    assert r.status_code == 422


# KPIs on real data

def test_anti_sway_reduces_sway_for_every_load(client):
    rows = client.get("/v1/kpi/sway_comparison").json()
    assert len(rows) == 4
    for row in rows:
        assert float(row["max_sway_on_rad"]) < float(row["max_sway_off_rad"])
        assert float(row["sway_reduction_pct"]) > 30


def test_hoist_torque_rises_linearly_with_load(client):
    rows = client.get("/v1/kpi/hoist_torque_vs_load").json()
    torques = [float(r["mean_hoist_torque"]) for r in rows]
    assert torques == sorted(torques)
    assert float(rows[0]["r2"]) > 0.8


def test_load_spectrum(client):
    r = client.get("/v1/cranes/ilmatar/load_spectrum").json()
    assert r["spectrum_class"] == "L1 light"
    assert 0 < float(r["km"]) < 0.125


def test_data_quality_finds_the_glitch(client):
    jumps = client.get("/v1/data_quality/position_jumps").json()
    assert len(jumps) == 2 and all(j["cycle_id"] == 8 for j in jumps)


# Write endpoints

def sample(ts, **extra):
    return {"ts": ts, "bridge_speed_pct": 10, "bridge_pos_m": 20.0, "trolley_pos_m": 5.0, **extra}


def test_write_without_api_key_is_401(client):
    r = client.post("/v1/cranes/ilmatar/telemetry", json={"samples": [sample("2026-12-03T10:00:00Z")]})
    assert r.status_code == 401
    r = client.post("/v1/cranes/ilmatar/telemetry", headers={"X-API-Key": "wrong"},
                    json={"samples": [sample("2026-12-03T10:00:00Z")]})
    assert r.status_code == 401


def test_ingest_telemetry_201_then_duplicate_409(client):
    batch = {"samples": [sample("2026-12-03T10:00:00Z"), sample("2026-12-03T10:00:00.25Z")]}
    r = client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH, json=batch)
    assert r.status_code == 201 and r.json() == {"inserted": 2}
    r = client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH,
                    json={"samples": [sample("2026-12-03T10:00:01Z"), sample("2026-12-03T10:00:00Z")]})
    assert r.status_code == 409
    # all or nothing: the new sample of the rejected batch must not exist
    r = client.get("/v1/cranes/ilmatar/telemetry",
                   params={"start": "2026-12-03T10:00:00Z", "end": "2026-12-03T10:00:02Z"})
    assert r.json()["count"] == 2


def test_ingest_validation_422(client):
    too_fast = {"samples": [sample("2026-12-03T11:00:00Z", hoist_speed_pct=400)]}
    assert client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH, json=too_fast).status_code == 422
    no_tz = {"samples": [sample("2026-12-03T11:00:00")]}
    assert client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH, json=no_tz).status_code == 422
    unknown_cycle = {"samples": [sample("2026-12-03T11:00:00Z", cycle_id=99)]}
    assert client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH, json=unknown_cycle).status_code == 422
    assert client.post("/v1/cranes/ilmatar/telemetry", headers=AUTH, json={"samples": []}).status_code == 422


def test_ingest_unknown_crane_404(client):
    r = client.post("/v1/cranes/nope/telemetry", headers=AUTH, json={"samples": [sample("2026-12-03T12:00:00Z")]})
    assert r.status_code == 404


def test_create_and_read_event(client):
    event = {"ts": "2026-12-03T09:00:00Z", "event_type": "inspection", "severity": 2,
             "description": "Annual inspection, hoist rope OK, brake lining at 70 %"}
    r = client.post("/v1/cranes/ilmatar/events", headers=AUTH, json=event)
    assert r.status_code == 201
    location = r.headers["Location"]
    assert client.get(location).json()["event_type"] == "inspection"
    listed = client.get("/v1/cranes/ilmatar/events", params={"event_type": "inspection"}).json()
    assert len(listed) == 1


def test_event_validation_422(client):
    bad = {"ts": "2026-12-03T09:00:00Z", "event_type": "party", "description": "nope"}
    assert client.post("/v1/cranes/ilmatar/events", headers=AUTH, json=bad).status_code == 422
