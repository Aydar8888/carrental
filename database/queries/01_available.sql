SELECT car.id, car.plate_number, car.brand, car.model, category.daily_price
FROM cars AS car
JOIN car_categories AS category ON category.id = car.category_id
WHERE NOT EXISTS (
    SELECT 1
    FROM bookings AS booking
    WHERE booking.car_id = car.id
      AND booking.status <> 'cancelled'
      AND booking.start_date <= CURRENT_DATE
      AND booking.end_date > CURRENT_DATE
)
AND NOT EXISTS (
    SELECT 1
    FROM maintenance AS work
    WHERE work.car_id = car.id
      AND work.start_date <= CURRENT_DATE
      AND work.end_date > CURRENT_DATE
)
AND NOT EXISTS (
    SELECT 1
    FROM rentals AS rental
    JOIN bookings AS booking ON booking.id = rental.booking_id
    WHERE booking.car_id = car.id
      AND rental.returned_at IS NULL
)
ORDER BY category.daily_price, car.id;
