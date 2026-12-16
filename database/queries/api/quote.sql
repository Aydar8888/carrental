WITH request AS (
    SELECT %s::integer AS days, %s::integer AS car_id
),
prices AS (
    SELECT
        tariff.code,
        category.daily_price AS original_rate,
        request.days,
        ROUND(category.daily_price * (100 - tariff.discount_pct) / 100, 2) AS daily_rate
    FROM request
    JOIN cars AS car ON car.id = request.car_id
    JOIN car_categories AS category ON category.id = car.category_id
    JOIN tariffs AS tariff ON tariff.min_days <= request.days
)
SELECT
    code,
    original_rate,
    days,
    daily_rate,
    daily_rate * days AS base_amount,
    (original_rate - daily_rate) * days AS savings
FROM prices
ORDER BY base_amount, code
