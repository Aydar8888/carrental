SELECT
    car.*,
    category.daily_price,
    category.daily_price * (%(end)s::date - %(start)s::date) AS base_amount
FROM cars AS car
JOIN car_categories AS category ON category.id = car.category_id
WHERE (%(branch_id)s::int IS NULL OR car.branch_id = %(branch_id)s)
  AND NOT EXISTS (
      SELECT 1
      FROM bookings AS booking
      WHERE booking.car_id = car.id
        AND booking.status <> 'cancelled'
        AND booking.start_date < %(end)s
        AND booking.end_date > %(start)s
  )
  AND NOT EXISTS (
      SELECT 1
      FROM maintenance AS work
      WHERE work.car_id = car.id
        AND work.start_date < %(end)s
        AND work.end_date > %(start)s
  )
  AND NOT EXISTS (
      SELECT 1
      FROM rentals AS rental
      JOIN bookings AS booking ON booking.id = rental.booking_id
      WHERE booking.car_id = car.id
        AND rental.returned_at IS NULL
        AND %(start)s <= CURRENT_DATE
  )
ORDER BY category.daily_price {order}, car.id
LIMIT %(limit)s OFFSET %(offset)s
