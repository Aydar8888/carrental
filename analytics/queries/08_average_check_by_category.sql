SELECT c.id AS category_id, c.name AS category_name, count(*) AS closed_rentals,
       round(avg(balance.charges), 2) AS average_check
FROM analytics.rental_activity AS a
JOIN public.car_categories AS c ON c.id = a.category_id
JOIN analytics.rental_balances AS balance ON balance.rental_id = a.rental_id
WHERE a.closed_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND a.closed_at < (CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC')
GROUP BY c.id, c.name
ORDER BY average_check DESC, c.id;
