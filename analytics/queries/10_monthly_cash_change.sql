SELECT c.id AS customer_id, c.full_name, sum(m.paid) AS paid, sum(m.refunded) AS refunded,
       sum(m.net_cash) AS net_spend, count(DISTINCT m.rental_id) AS rentals_with_payments
FROM analytics.cash_movements AS m JOIN public.customers AS c ON c.id = m.customer_id
WHERE m.posted_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND m.posted_at < (CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC')
GROUP BY c.id, c.full_name
HAVING sum(m.net_cash) > 0
ORDER BY net_spend DESC, c.id
LIMIT :row_limit;
