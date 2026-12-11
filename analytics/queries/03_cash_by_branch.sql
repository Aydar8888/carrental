SELECT a.rental_id, a.booking_id, a.car_id, c.make, c.model, b.name AS branch_name,
       a.issued_at, a.returned_at, a.closed_at,
       CASE WHEN a.closed_at IS NOT NULL THEN 'closed'
            WHEN a.returned_at IS NOT NULL THEN 'awaiting_settlement'
            ELSE 'on_rent' END AS rental_state,
       balance.charges, balance.rental_paid, balance.rental_due, balance.deposit_balance
FROM analytics.rental_activity AS a
JOIN public.cars AS c ON c.id = a.car_id
JOIN public.branches AS b ON b.id = a.branch_id
JOIN analytics.rental_balances AS balance ON balance.rental_id = a.rental_id
WHERE a.customer_id = :customer_id
ORDER BY a.issued_at DESC, a.rental_id DESC
LIMIT :row_limit OFFSET :row_offset;
