WITH totals AS (
    SELECT car_id, sum(net_cash) AS net_cash, sum(maintenance_cost) AS maintenance_cost
    FROM analytics.mv_car_result_daily
    WHERE day >= :date_from AND day < :date_to
    GROUP BY car_id
),
car_totals AS (
    SELECT c.id AS car_id, c.make, c.model, coalesce(t.net_cash, 0) AS net_cash,
           coalesce(t.maintenance_cost, 0) AS maintenance_cost
    FROM public.cars AS c LEFT JOIN totals AS t ON t.car_id = c.id
),
results AS (
    SELECT car_id, make, model, net_cash, maintenance_cost,
           net_cash - maintenance_cost AS operating_result
    FROM car_totals
)
SELECT car_id, make, model, net_cash, maintenance_cost, operating_result,
       CASE WHEN net_cash > 0 THEN round(100 * operating_result / net_cash, 2) END AS margin_pct
FROM results
ORDER BY operating_result DESC, car_id;
