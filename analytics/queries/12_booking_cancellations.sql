WITH branch_counts AS (
    SELECT b.id AS branch_id,
           b.name AS branch_name,
           count(q.id) AS bookings_created,
           count(q.id) FILTER (WHERE q.status = 'cancelled') AS cancelled,
           count(q.id) FILTER (WHERE q.status = 'expired') AS expired
    FROM public.branches AS b
    LEFT JOIN public.bookings AS q
        ON q.branch_id = b.id
        AND q.created_at >= (CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC')
        AND q.created_at < (CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC')
    GROUP BY b.id, b.name
)
SELECT branch_id, branch_name, bookings_created, cancelled, expired,
       round(100.0 * cancelled / nullif(bookings_created, 0), 2) AS cancellation_pct
FROM branch_counts
ORDER BY cancelled DESC, branch_id;
