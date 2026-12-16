SELECT
    customer.id,
    customer.full_name,
    COUNT(*) AS rentals_count,
    SUM(payment.amount) AS spent
FROM customers AS customer
JOIN bookings AS booking ON booking.customer_id = customer.id
JOIN rentals AS rental ON rental.booking_id = booking.id
JOIN payments AS payment ON payment.rental_id = rental.id
GROUP BY customer.id
HAVING COUNT(*) >= 2
ORDER BY spent DESC, customer.id
LIMIT 10;
