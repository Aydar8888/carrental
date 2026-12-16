INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
VALUES (1, CURRENT_DATE - 10, CURRENT_DATE - 9, 'ТО', 800);
REFRESH MATERIALIZED VIEW monthly_revenue;
