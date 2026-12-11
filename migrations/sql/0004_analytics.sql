CREATE SCHEMA analytics;
REVOKE ALL ON SCHEMA analytics FROM PUBLIC;

CREATE VIEW analytics.rental_activity AS
SELECT r.id AS rental_id, r.booking_id, r.car_id, b.branch_id, b.customer_id,
       t.category_id, r.issued_at, r.returned_at, r.closed_at
FROM public.rentals AS r
JOIN public.bookings AS b ON b.id = r.booking_id
JOIN public.tariffs AS t ON t.id = b.tariff_id;

CREATE VIEW analytics.cash_movements AS
SELECT p.id AS payment_id, a.rental_id, a.car_id, a.branch_id, a.customer_id,
       p.posted_at, (p.posted_at AT TIME ZONE 'UTC')::date AS cash_day,
       CASE WHEN p.kind = 'rental_payment' THEN p.amount ELSE 0 END AS paid,
       CASE WHEN p.kind = 'rental_refund' THEN p.amount ELSE 0 END AS refunded,
       CASE WHEN p.kind = 'rental_payment' THEN p.amount ELSE -p.amount END AS net_cash
FROM public.payments AS p
JOIN analytics.rental_activity AS a ON a.rental_id = p.rental_id
WHERE p.kind IN ('rental_payment', 'rental_refund');

CREATE VIEW analytics.rental_balances AS
SELECT r.id AS rental_id, balance.charges, balance.rental_paid, balance.rental_due,
       balance.deposit_due AS deposit_balance
FROM public.rentals AS r
CROSS JOIN LATERAL rental_ops.rental_balance(r.id) AS balance;

CREATE VIEW analytics.car_service_status AS
SELECT c.id AS car_id, c.branch_id, c.category_id, c.status, c.mileage_km,
       last_service.completed_at AS last_service_at,
       coalesce(last_service.completed_mileage_km, c.commissioned_mileage_km)::bigint
           + cat.service_interval_km AS next_service_km,
       coalesce((last_service.completed_at AT TIME ZONE 'UTC')::date, c.commissioned_on)
           + cat.service_interval_days AS next_service_on,
       EXISTS (
           SELECT FROM public.maintenance AS m
           WHERE m.car_id = c.id AND m.kind = 'scheduled_service' AND m.status IN ('planned', 'in_progress')
       ) AS service_scheduled
FROM public.cars AS c
JOIN public.car_categories AS cat ON cat.id = c.category_id
LEFT JOIN LATERAL (
    SELECT m.completed_at, m.completed_mileage_km
    FROM public.maintenance AS m
    WHERE m.car_id = c.id AND m.kind = 'scheduled_service' AND m.status = 'completed'
    ORDER BY m.completed_at DESC, m.id DESC
    LIMIT 1
) AS last_service ON true;

CREATE MATERIALIZED VIEW analytics.mv_branch_cash_daily AS
SELECT branch_id, cash_day, sum(paid) AS paid, sum(refunded) AS refunded,
       sum(net_cash) AS net_cash, count(*) AS cash_operations
FROM analytics.cash_movements
GROUP BY branch_id, cash_day
WITH DATA;

CREATE UNIQUE INDEX uq_mv_branch_cash_daily
ON analytics.mv_branch_cash_daily (branch_id, cash_day);

CREATE MATERIALIZED VIEW analytics.mv_car_result_daily AS
WITH daily_events AS (
    SELECT car_id, cash_day AS day, net_cash, 0::numeric AS maintenance_cost
    FROM analytics.cash_movements
    UNION ALL
    SELECT car_id, (completed_at AT TIME ZONE 'UTC')::date, 0::numeric, cost_amount
    FROM public.maintenance WHERE status = 'completed'
)
SELECT car_id, day, sum(net_cash) AS net_cash, sum(maintenance_cost) AS maintenance_cost
FROM daily_events
GROUP BY car_id, day
WITH DATA;

CREATE UNIQUE INDEX uq_mv_car_result_daily
ON analytics.mv_car_result_daily (car_id, day);
