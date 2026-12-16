WITH income AS (
    SELECT booking.car_id, SUM(payment.amount) AS revenue
    FROM bookings AS booking
    JOIN rentals AS rental ON rental.booking_id = booking.id
    JOIN payments AS payment ON payment.rental_id = rental.id
    GROUP BY booking.car_id
),
costs AS (
    SELECT car_id, SUM(cost) AS expenses
    FROM maintenance
    WHERE end_date <= CURRENT_DATE
    GROUP BY car_id
),
balance AS (
    SELECT
        car.branch_id,
        car.plate_number,
        COALESCE(income.revenue, 0) AS revenue,
        COALESCE(costs.expenses, 0) AS expenses
    FROM cars AS car
    LEFT JOIN income ON income.car_id = car.id
    LEFT JOIN costs ON costs.car_id = car.id
)
SELECT
    branch_id,
    plate_number,
    revenue,
    expenses,
    revenue - expenses AS net_cash,
    RANK() OVER (PARTITION BY branch_id ORDER BY revenue - expenses DESC) AS position
FROM balance
ORDER BY branch_id, position, plate_number;
