WITH limits AS (
    SELECT CAST(:date_from AS date) AS first_month, CAST(:date_to AS date) AS exclusive_end
    WHERE extract(day FROM CAST(:date_from AS date)) = 1
      AND extract(day FROM CAST(:date_to AS date)) = 1
      AND CAST(:date_from AS date) < CAST(:date_to AS date)
),
-- Предыдущий месяц нужен для сравнения с первым месяцем отчёта.
months AS (
    SELECT month::date
    FROM limits AS l
    CROSS JOIN generate_series(
        l.first_month::timestamp - interval '1 month',
        l.exclusive_end::timestamp - interval '1 month',
        interval '1 month'
    ) AS g(month)
),
totals AS (
    SELECT date_trunc('month', d.cash_day::timestamp)::date AS month, sum(d.net_cash) AS net_cash
    FROM analytics.mv_branch_cash_daily AS d CROSS JOIN limits AS l
    WHERE d.cash_day >= (l.first_month - interval '1 month')::date AND d.cash_day < l.exclusive_end
    GROUP BY 1
),
compared AS (
    SELECT m.month,
           coalesce(t.net_cash, 0) AS net_cash,
           lag(coalesce(t.net_cash, 0)) OVER (ORDER BY m.month) AS previous_net_cash
    FROM months AS m
    LEFT JOIN totals AS t USING (month)
),
changes AS (
    SELECT month, net_cash, previous_net_cash, net_cash - previous_net_cash AS change_amount
    FROM compared
)
SELECT c.month, c.net_cash, c.previous_net_cash, c.change_amount,
       round(100 * c.change_amount / nullif(abs(c.previous_net_cash), 0), 2) AS change_pct
FROM changes AS c CROSS JOIN limits AS l
WHERE c.month >= l.first_month
ORDER BY c.month;
