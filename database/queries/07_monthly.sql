WITH history AS (
    SELECT
        branch_id,
        month,
        revenue,
        LAG(month) OVER timeline AS previous_month,
        LAG(revenue) OVER timeline AS previous_revenue,
        SUM(revenue) OVER timeline AS running_total
    FROM monthly_revenue
    WINDOW timeline AS (PARTITION BY branch_id ORDER BY month)
),
growth AS (
    SELECT
        branch_id,
        month,
        revenue,
        previous_month,
        ROUND(100 * (revenue - previous_revenue) / NULLIF(previous_revenue, 0), 2) AS growth_pct,
        running_total
    FROM history
)
SELECT
    branch.name,
    growth.month,
    growth.revenue,
    growth.previous_month,
    growth.growth_pct,
    growth.running_total,
    RANK() OVER (PARTITION BY growth.month ORDER BY growth.revenue DESC) AS position
FROM growth
JOIN branches AS branch ON branch.id = growth.branch_id
ORDER BY growth.month, position, branch.id;
