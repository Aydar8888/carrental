WITH issues AS (
    SELECT car_id, count(*) AS rentals_issued
    FROM analytics.rental_activity
    WHERE issued_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
      AND issued_at < (CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC')
    GROUP BY car_id
)
SELECT c.id AS car_id, c.make, c.model, i.rentals_issued,
       dense_rank() OVER (ORDER BY i.rentals_issued DESC) AS popularity_rank
FROM issues AS i JOIN public.cars AS c ON c.id = i.car_id
ORDER BY popularity_rank, c.id
LIMIT :row_limit;
