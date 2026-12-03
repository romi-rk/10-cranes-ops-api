/* 05  Load spectrum factor of this test session (crane design view).
   For hoist mechanisms the spectrum factor is
       km = sum( (P_i / P_max)^3 * t_i / T )
   P_i  measured load during each transport (load cell, tonnes, clipped at 0)
   P_max rated capacity from the cranes table (3.2 t)
   t_i  transport duration, T total transport time.
   ISO 4301 / FEM style classes: km <= 0.125 light, <= 0.25 medium, <= 0.5 heavy, above very heavy. */

WITH loads AS (
    SELECT t.crane_id,
           greatest(t.mean_load_t, 0)              AS p_t,
           c.rated_capacity_kg / 1000.0            AS p_max_t,
           t.duration_s
    FROM transports t
    JOIN cranes c USING (crane_id)
    WHERE t.is_valid
)
SELECT crane_id,
       count(*)                                                        AS transports,
       round(sum(duration_s) / 3600, 3)                                AS loaded_travel_h,
       round(max(p_t)::numeric, 3)                                     AS max_load_t,
       round((sum(power(p_t / p_max_t, 3) * duration_s) / sum(duration_s))::numeric, 4) AS km,
       CASE
           WHEN sum(power(p_t / p_max_t, 3) * duration_s) / sum(duration_s) <= 0.125 THEN 'L1 light'
           WHEN sum(power(p_t / p_max_t, 3) * duration_s) / sum(duration_s) <= 0.25  THEN 'L2 medium'
           WHEN sum(power(p_t / p_max_t, 3) * duration_s) / sum(duration_s) <= 0.5   THEN 'L3 heavy'
           ELSE 'L4 very heavy'
       END                                                             AS spectrum_class
FROM loads
GROUP BY crane_id;
