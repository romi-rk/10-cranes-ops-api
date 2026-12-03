/* 02  Does anti sway control work, and what does it cost in cycle time?
   Conditional aggregation (FILTER) compares sway control on vs off for every load.
   Only transports that pass the data quality check are used. */

SELECT load_kg,
       round(avg(max_sway_rad)     FILTER (WHERE sway_control), 4)      AS max_sway_on_rad,
       round(avg(max_sway_rad)     FILTER (WHERE NOT sway_control), 4)  AS max_sway_off_rad,
       round(100 * (1 - avg(max_sway_rad) FILTER (WHERE sway_control)
                      / avg(max_sway_rad) FILTER (WHERE NOT sway_control)), 1) AS sway_reduction_pct,
       round(avg(arrival_sway_rad) FILTER (WHERE sway_control), 4)      AS arrival_sway_on_rad,
       round(avg(arrival_sway_rad) FILTER (WHERE NOT sway_control), 4)  AS arrival_sway_off_rad,
       round(avg(duration_s)       FILTER (WHERE sway_control), 1)      AS transport_on_s,
       round(avg(duration_s)       FILTER (WHERE NOT sway_control), 1)  AS transport_off_s
FROM transports
WHERE is_valid
GROUP BY load_kg
ORDER BY load_kg;
