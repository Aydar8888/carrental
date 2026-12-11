SELECT a.rental_id, a.booking_id, a.customer_id, a.branch_id, a.issued_at, a.returned_at,
       balance.charges, balance.rental_paid, balance.rental_due, balance.deposit_balance
FROM analytics.rental_activity AS a
JOIN analytics.rental_balances AS balance ON balance.rental_id = a.rental_id
WHERE a.closed_at IS NULL AND balance.rental_due > 0
ORDER BY balance.rental_due DESC, a.rental_id
LIMIT :row_limit OFFSET :row_offset;
