/* 04  How long does the load wait at a station between two transports?
   LAG() looks back to the previous transport in the same cycle; the gap between
   its arrival and the next departure is the dwell time (lowering, lifting, waiting
   for sway to settle). percentile_cont gives a robust median. */

WITH ordered AS (
    SELECT cycle_id, load_kg, sway_control, started_at,
           lag(ended_at) OVER (PARTITION BY cycle_id ORDER BY started_at) AS previous_arrival
    FROM transports
    WHERE is_valid
),
dwell AS (
    SELECT cycle_id, load_kg, sway_control,
           extract(epoch FROM started_at - previous_arrival) AS dwell_s
    FROM ordered
    WHERE previous_arrival IS NOT NULL
)
SELECT cycle_id, load_kg, sway_control,
       count(*)                                                              AS stops,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY dwell_s)::numeric, 1) AS median_dwell_s,
       round(max(dwell_s)::numeric, 1)                                       AS max_dwell_s
FROM dwell
GROUP BY cycle_id, load_kg, sway_control
ORDER BY cycle_id;
