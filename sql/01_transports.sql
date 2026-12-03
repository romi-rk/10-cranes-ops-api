/* 01  Transport detection: turn raw 4 Hz PLC telemetry into business events.

   The crane drives an L shaped path between two load stations:
     station A  around bridge 16 to 17 m, trolley 2 m
     station B  around bridge 23 m,        trolley 9 m
   A "transport" is the time between leaving one station and arriving at the other.

   Technique: gaps and islands.
     1. label every sample with its station (A, B or none)
     2. collapse consecutive samples at the same station into one "visit"
        (row_number difference trick)
     3. LEAD() pairs each visit with the next one; the gap between them is a transport
     4. aggregate the raw samples inside each transport window */

DROP MATERIALIZED VIEW IF EXISTS transports CASCADE;

CREATE MATERIALIZED VIEW transports AS
WITH zoned AS (
    SELECT crane_id, cycle_id, ts,
           CASE
               WHEN bridge_pos_m < 18 AND trolley_pos_m < 3 THEN 'A'
               WHEN bridge_pos_m > 22 AND trolley_pos_m > 8 THEN 'B'
           END AS station
    FROM telemetry
),
station_samples AS (
    SELECT *,
           row_number() OVER (PARTITION BY crane_id, cycle_id ORDER BY ts)
         - row_number() OVER (PARTITION BY crane_id, cycle_id, station ORDER BY ts) AS island
    FROM zoned
    WHERE station IS NOT NULL
),
visits AS (
    SELECT crane_id, cycle_id, station, min(ts) AS arrived, max(ts) AS departed
    FROM station_samples
    GROUP BY crane_id, cycle_id, station, island
),
legs AS (
    SELECT crane_id, cycle_id,
           station                                   AS from_station,
           departed                                  AS started_at,
           lead(station) OVER w                      AS to_station,
           lead(arrived) OVER w                      AS ended_at
    FROM visits
    WINDOW w AS (PARTITION BY crane_id, cycle_id ORDER BY arrived)
),
metrics AS (
    /* LATERAL: for each transport, one index range scan on (crane_id, ts)
       instead of comparing every transport with every sample */
    SELECT l.crane_id, l.cycle_id, l.from_station, l.to_station, l.started_at, l.ended_at, w.*
    FROM legs l
    CROSS JOIN LATERAL (
        SELECT count(*)                                                        AS samples,
               max(sqrt(t.bridge_rope_angle_rad ^ 2 + t.trolley_rope_angle_rad ^ 2)) AS max_sway_rad,
               max(abs(t.bridge_torque))                                       AS peak_bridge_torque,
               max(abs(t.trolley_torque))                                      AS peak_trolley_torque,
               max(abs(t.hoist_torque))                                        AS peak_hoist_torque,
               avg(t.load_tare_t)                                              AS mean_load_t,
               avg(t.alarm::int)                                               AS alarm_share
        FROM telemetry t
        WHERE t.crane_id = l.crane_id
          AND t.ts BETWEEN l.started_at AND l.ended_at
    ) w
    WHERE l.to_station IS NOT NULL
)
SELECT row_number() OVER (ORDER BY m.started_at)::int                  AS transport_id,
       m.crane_id, m.cycle_id, c.load_kg, c.sway_control,
       m.from_station || m.to_station                                  AS direction,
       m.started_at, m.ended_at,
       round(extract(epoch FROM m.ended_at - m.started_at)::numeric, 2) AS duration_s,
       m.samples,
       round(m.max_sway_rad::numeric, 4)                               AS max_sway_rad,
       /* sway left over when the load arrives: max rope angle in the 5 s after arrival */
       (SELECT round(max(sqrt(a.bridge_rope_angle_rad ^ 2 + a.trolley_rope_angle_rad ^ 2))::numeric, 4)
          FROM telemetry a
         WHERE a.crane_id = m.crane_id
           AND a.ts BETWEEN m.ended_at AND m.ended_at + interval '5 seconds') AS arrival_sway_rad,
       round(m.peak_bridge_torque::numeric, 1) AS peak_bridge_torque,
       round(m.peak_trolley_torque::numeric, 1) AS peak_trolley_torque,
       round(m.peak_hoist_torque::numeric, 1) AS peak_hoist_torque,
       round(m.mean_load_t::numeric, 3)                                AS mean_load_t,
       round(m.alarm_share::numeric, 3)                                AS alarm_share,
       /* data quality: about 13 m of travel cannot be done in under 10 s on this crane */
       extract(epoch FROM m.ended_at - m.started_at) >= 10             AS is_valid
FROM metrics m
JOIN test_cycles c USING (cycle_id);

CREATE UNIQUE INDEX transports_pk ON transports (transport_id);
CREATE INDEX transports_cycle ON transports (crane_id, cycle_id);
