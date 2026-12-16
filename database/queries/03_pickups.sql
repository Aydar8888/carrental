SELECT id, car_id, customer_id, start_date
FROM bookings
WHERE status = 'confirmed'
  AND start_date >= CURRENT_DATE
ORDER BY start_date, id
LIMIT 20;
