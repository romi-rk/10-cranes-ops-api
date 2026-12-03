/* 06  Alarm behaviour: how often does the alarm bit switch on, and for how long?
   Gaps and islands again: consecutive alarm samples form one episode.
   Episodes per minute normalise for the different cycle lengths. */

WITH flagged AS (
    SELECT cycle_id, ts, alarm,
           row_number() OVER (PARTITION BY cycle_id ORDER BY ts)
         - row_number() OVER (PARTITION BY cycle_id, alarm ORDER BY ts) AS island
    FROM telemetry
),
episodes AS (
    SELECT cycle_id, island, min(ts) AS started_at, count(*) * 0.25 AS duration_s
    FROM flagged
    WHERE alarm
    GROUP BY cycle_id, island
),
cycle_length AS (
    SELECT cycle_id, extract(epoch FROM max(ts) - min(ts)) / 60 AS minutes
    FROM telemetry
    GROUP BY cycle_id
)
SELECT c.cycle_id, tc.load_kg, tc.sway_control,
       round(c.minutes::numeric, 1)                             AS cycle_min,
       count(e.*)                                               AS alarm_episodes,
       round((count(e.*) / c.minutes)::numeric, 1)              AS episodes_per_min,
       round(coalesce(max(e.duration_s), 0)::numeric, 2)        AS longest_episode_s
FROM cycle_length c
JOIN test_cycles tc USING (cycle_id)
LEFT JOIN episodes e USING (cycle_id)
GROUP BY c.cycle_id, tc.load_kg, tc.sway_control, c.minutes
ORDER BY c.cycle_id;
