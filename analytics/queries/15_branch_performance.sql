WITH limits AS (
    SELECT CAST(:date_from AS date) AS first_day, CAST(:date_to AS date) AS after_last_day,
           CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC' AS starts_at,
           CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC' AS ends_at
),
cash AS (
    SELECT d.branch_id, sum(d.net_cash) AS net_cash
    FROM analytics.mv_branch_cash_daily AS d CROSS JOIN limits AS l
    WHERE d.cash_day >= l.first_day AND d.cash_day < l.after_last_day
    GROUP BY d.branch_id
),
bookings AS (
    SELECT b.branch_id, count(*) AS bookings_created,
           count(*) FILTER (WHERE b.status = 'cancelled') AS cancelled,
           count(*) FILTER (WHERE b.status = 'expired') AS expired
    FROM public.bookings AS b CROSS JOIN limits AS l
    WHERE b.created_at >= l.starts_at AND b.created_at < l.ends_at
    GROUP BY b.branch_id
),
-- Выдачи, возвраты и закрытия относятся к разным датам.
issued AS (
    SELECT a.branch_id, count(*) AS rentals_issued
    FROM analytics.rental_activity AS a CROSS JOIN limits AS l
    WHERE a.issued_at >= l.starts_at AND a.issued_at < l.ends_at
    GROUP BY a.branch_id
),
returned AS (
    SELECT a.branch_id, count(*) AS rentals_returned,
           round(avg(extract(epoch FROM (a.returned_at - a.issued_at))) / 3600, 2) AS average_hours
    FROM analytics.rental_activity AS a CROSS JOIN limits AS l
    WHERE a.returned_at >= l.starts_at AND a.returned_at < l.ends_at
    GROUP BY a.branch_id
),
closed AS (
    SELECT a.branch_id, count(*) AS rentals_closed, round(avg(balance.charges), 2) AS average_check
    FROM analytics.rental_activity AS a
    JOIN analytics.rental_balances AS balance ON balance.rental_id = a.rental_id
    CROSS JOIN limits AS l
    WHERE a.closed_at >= l.starts_at AND a.closed_at < l.ends_at
    GROUP BY a.branch_id
)
SELECT branch.id AS branch_id, branch.name AS branch_name, coalesce(cash.net_cash, 0) AS net_cash,
       coalesce(bookings.bookings_created, 0) AS bookings_created, coalesce(bookings.cancelled, 0) AS cancelled,
       coalesce(bookings.expired, 0) AS expired,
       round(100.0 * bookings.cancelled / nullif(bookings.bookings_created, 0), 2) AS cancellation_pct,
       coalesce(issued.rentals_issued, 0) AS rentals_issued,
       coalesce(returned.rentals_returned, 0) AS rentals_returned, returned.average_hours,
       coalesce(closed.rentals_closed, 0) AS rentals_closed, closed.average_check,
       dense_rank() OVER (ORDER BY coalesce(cash.net_cash, 0) DESC) AS cash_rank
FROM public.branches AS branch
LEFT JOIN cash ON cash.branch_id = branch.id
LEFT JOIN bookings ON bookings.branch_id = branch.id
LEFT JOIN issued ON issued.branch_id = branch.id
LEFT JOIN returned ON returned.branch_id = branch.id
LEFT JOIN closed ON closed.branch_id = branch.id
ORDER BY cash_rank, branch.id;
