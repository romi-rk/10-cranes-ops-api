/* 03  How does hoist motor torque scale with the load on the hook?
   Steady hoisting up = hoist speed above 50 % of nominal.
   Postgres regression aggregates (regr_slope, regr_intercept, regr_r2) fit
   torque = intercept + slope * load directly in SQL.
   The intercept is the torque needed for the empty hook block and ropes. */

WITH hoisting AS (
    SELECT c.load_kg, t.hoist_torque
    FROM telemetry t
    JOIN test_cycles c USING (cycle_id)
    WHERE t.hoist_speed_pct > 50
),
per_load AS (
    SELECT load_kg,
           count(*)                         AS samples,
           round(avg(hoist_torque)::numeric, 1)    AS mean_hoist_torque,
           round(stddev(hoist_torque)::numeric, 1) AS std_hoist_torque
    FROM hoisting
    GROUP BY load_kg
),
fit AS (
    SELECT round(regr_slope(hoist_torque, load_kg)::numeric, 4)     AS slope_per_kg,
           round(regr_intercept(hoist_torque, load_kg)::numeric, 1) AS intercept,
           round(regr_r2(hoist_torque, load_kg)::numeric, 3)        AS r2
    FROM hoisting
)
SELECT p.*, f.slope_per_kg, f.intercept, f.r2,
       round(f.intercept + f.slope_per_kg * 3200, 0) AS predicted_torque_at_rated_3200kg
FROM per_load p CROSS JOIN fit f
ORDER BY p.load_kg;
