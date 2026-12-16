WITH sample AS (
    SELECT i, CURRENT_DATE - 1500 + i / 40 AS rental_day
    FROM generate_series(0, current_setting('rental.rows')::INTEGER - 1) AS i
)
INSERT INTO bookings (customer_id, car_id, start_date, end_date, agreed_daily_price, status)
SELECT
    1 + (i * 37 + i / 40) % 150,
    1 + i % 40,
    rental_day,
    rental_day + 1,
    2000,
    CASE WHEN i % 7 = 0 THEN 'cancelled' ELSE 'confirmed' END
FROM sample;

ANALYZE bookings;
ANALYZE cars;
ANALYZE customers;
