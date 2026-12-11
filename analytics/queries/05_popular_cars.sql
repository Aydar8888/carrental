WITH months AS (
    SELECT month::date
    FROM generate_series(
        date_trunc('month', CAST(:date_from AS date)::timestamp),
        date_trunc('month', (CAST(:date_to AS date) - 1)::timestamp),
        interval '1 month'
    ) AS g(month)
),
totals AS (
    SELECT date_trunc('month', cash_day::timestamp)::date AS month,
           sum(paid) AS paid, sum(refunded) AS refunded, sum(net_cash) AS net_cash
    FROM analytics.mv_branch_cash_daily
    WHERE cash_day >= :date_from AND cash_day < :date_to
    GROUP BY 1
)
SELECT m.month, coalesce(t.paid, 0) AS paid, coalesce(t.refunded, 0) AS refunded,
       coalesce(t.net_cash, 0) AS net_cash
FROM months AS m LEFT JOIN totals AS t USING (month)
ORDER BY m.month;
