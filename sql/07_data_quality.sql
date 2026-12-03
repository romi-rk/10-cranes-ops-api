/* 07  Data quality: find physically impossible position jumps.
   The position derivative between two consecutive samples gives a speed.
   An overhead crane bridge or trolley moving faster than 3 m/s is a sensor
   or logging glitch, not real motion. These glitches explain the transports
   flagged is_valid = false in 01_transports.sql. */

WITH deltas AS (
    SELECT cycle_id, ts,
           bridge_pos_m, trolley_pos_m,
           extract(epoch FROM ts - lag(ts) OVER w)                      AS dt_s,
           abs(bridge_pos_m  - lag(bridge_pos_m)  OVER w)               AS d_bridge_m,
           abs(trolley_pos_m - lag(trolley_pos_m) OVER w)               AS d_trolley_m
    FROM telemetry
    WINDOW w AS (PARTITION BY crane_id ORDER BY ts)
)
SELECT cycle_id, ts,
       round(dt_s::numeric, 2)                          AS dt_s,
       round(d_bridge_m::numeric, 3)                    AS jump_bridge_m,
       round(d_trolley_m::numeric, 3)                   AS jump_trolley_m,
       round((greatest(d_bridge_m, d_trolley_m) / dt_s)::numeric, 1) AS implied_speed_m_s
FROM deltas
WHERE dt_s > 0
  AND greatest(d_bridge_m, d_trolley_m) / dt_s > 3
ORDER BY ts;
