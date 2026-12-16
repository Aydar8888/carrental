SELECT
    branch_id,
    COUNT(*) AS debts,
    SUM(amount_due) AS total_due
FROM unpaid_rentals
GROUP BY branch_id
ORDER BY total_due DESC, branch_id;
