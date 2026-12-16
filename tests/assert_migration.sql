DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM bookings WHERE id = 1 AND customer_id = 1 AND car_id = 1
        AND channel = 'office' AND agreed_daily_price = 3200 AND end_date = CURRENT_DATE + 2) THEN
        RAISE EXCEPTION 'Ошибка сохранения брони при миграции';
    END IF;
END;
$$;
