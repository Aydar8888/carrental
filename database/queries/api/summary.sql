SELECT
    customer.id,
    customer.full_name,
    license.expiry_date,
    COALESCE(CURRENT_DATE BETWEEN license.issue_date AND license.expiry_date, FALSE) AS valid_today,
    COUNT(booking.id) AS bookings,
    COUNT(*) FILTER (WHERE booking.status = 'cancelled') AS cancelled,
    COUNT(rental.id) AS rentals,
    COALESCE(SUM(payment.amount), 0) AS paid,
    COALESCE(SUM(debt.amount_due), 0) AS outstanding
FROM customers AS customer
LEFT JOIN driver_licenses AS license ON license.customer_id = customer.id
LEFT JOIN bookings AS booking ON booking.customer_id = customer.id
LEFT JOIN rentals AS rental ON rental.booking_id = booking.id
LEFT JOIN payments AS payment ON payment.rental_id = rental.id
LEFT JOIN unpaid_rentals AS debt ON debt.rental_id = rental.id
WHERE customer.id = %s
GROUP BY customer.id, license.issue_date, license.expiry_date
