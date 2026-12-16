CREATE VIEW booking_details AS
SELECT b.id AS booking_id, b.customer_id, u.full_name, c.branch_id, c.id AS car_id,
       c.plate_number, c.brand, c.model, b.start_date, b.end_date, b.status, b.channel,
       b.agreed_daily_price * (b.end_date - b.start_date) AS base_amount
FROM bookings b
JOIN customers u ON u.id = b.customer_id
JOIN cars c ON c.id = b.car_id;

CREATE VIEW unpaid_rentals AS
SELECT r.id AS rental_id, d.branch_id, d.full_name, d.plate_number, r.returned_at,
       rental_total(r.id) AS amount_due
FROM rentals r
JOIN booking_details d ON d.booking_id = r.booking_id
LEFT JOIN payments p ON p.rental_id = r.id
WHERE r.returned_at IS NOT NULL AND p.id IS NULL;

CREATE MATERIALIZED VIEW monthly_revenue AS
SELECT c.branch_id, date_trunc('month', p.paid_at AT TIME ZONE 'Europe/Moscow')::DATE AS month,
       COUNT(*) AS payments_count, SUM(p.amount) AS revenue
FROM payments p
JOIN rentals r ON r.id = p.rental_id
JOIN bookings b ON b.id = r.booking_id
JOIN cars c ON c.id = b.car_id
GROUP BY 1, 2;

CREATE UNIQUE INDEX monthly_branch ON monthly_revenue (branch_id, month);
