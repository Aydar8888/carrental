SELECT booking_id, start_date, plate_number, status, base_amount
FROM booking_details
WHERE customer_id = 42
ORDER BY start_date DESC, booking_id DESC
LIMIT 10;
