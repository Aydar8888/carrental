SELECT b.id AS branch_id, b.name AS branch_name,
       coalesce(sum(d.paid), 0) AS paid, coalesce(sum(d.refunded), 0) AS refunded,
       coalesce(sum(d.net_cash), 0) AS net_cash, coalesce(sum(d.cash_operations), 0) AS cash_operations
FROM public.branches AS b
LEFT JOIN analytics.mv_branch_cash_daily AS d
    ON d.branch_id = b.id AND d.cash_day >= :date_from AND d.cash_day < :date_to
GROUP BY b.id, b.name
ORDER BY net_cash DESC, b.id;
