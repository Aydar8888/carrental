SELECT b.id AS branch_id, b.name AS branch_name, count(*) AS returned_rentals,
       round(avg(extract(epoch FROM (a.returned_at - a.issued_at))) / 3600, 2) AS average_hours
FROM analytics.rental_activity AS a JOIN public.branches AS b ON b.id = a.branch_id
WHERE a.returned_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
  AND a.returned_at < (CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC')
GROUP BY b.id, b.name
ORDER BY b.id;
