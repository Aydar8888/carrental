SELECT id, customer_id, start_date, end_date, status
FROM bookings
WHERE car_id = 7
ORDER BY start_date DESC, id DESC
LIMIT 10;
