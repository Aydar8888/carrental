WITH events AS (
    SELECT 'booking' AS kind, id, start_date, end_date, status
    FROM bookings
    WHERE car_id = %(car_id)s
      AND status <> 'cancelled'

    UNION ALL

    SELECT 'maintenance', id, start_date, end_date, NULL
    FROM maintenance
    WHERE car_id = %(car_id)s
)
SELECT kind, id, start_date, end_date, status
FROM events
WHERE daterange(start_date, end_date, '[)') && daterange(%(start)s, %(end)s, '[)')
ORDER BY start_date, kind, id
