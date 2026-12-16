SELECT
    channel,
    COUNT(*) AS total,
    ROUND(100.0 * COUNT(*) FILTER (WHERE status = 'cancelled') / COUNT(*), 2) AS cancelled_pct
FROM bookings
GROUP BY channel
ORDER BY channel;
