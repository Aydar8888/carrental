WITH contract AS (
    SELECT
        rental.id AS rental_id,
        booking.id AS booking_id,
        booking.end_date - booking.start_date AS days,
        booking.tariff,
        booking.discount_pct,
        booking.agreed_daily_price,
        COALESCE(booking.original_rate, booking.agreed_daily_price) AS original_rate,
        rental.deposit,
        rental.refunded_at,
        rental.late_fee
    FROM rentals AS rental
    JOIN bookings AS booking ON booking.id = rental.booking_id
    WHERE rental.id = %s
      AND rental.returned_at IS NOT NULL
)
SELECT
    contract.rental_id,
    contract.days,
    contract.tariff,
    contract.discount_pct,
    contract.deposit,
    contract.refunded_at,
    (contract.original_rate - contract.agreed_daily_price) * contract.days AS savings,
    contract.agreed_daily_price,
    contract.days * contract.agreed_daily_price AS base,
    COALESCE((
        SELECT SUM(agreed_price)
        FROM booking_services
        WHERE booking_id = contract.booking_id
    ), 0) AS services,
    contract.late_fee,
    inspection.damage_fee,
    rental_total(contract.rental_id) AS total,
    payment.paid_at,
    payment.payment_method,
    payment.id IS NOT NULL AS paid
FROM contract
JOIN inspections AS inspection ON inspection.rental_id = contract.rental_id
LEFT JOIN payments AS payment ON payment.rental_id = contract.rental_id
WHERE inspection.inspection_type = 'return'
