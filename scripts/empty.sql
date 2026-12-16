DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM branches) OR EXISTS (SELECT 1 FROM customers)
       OR EXISTS (SELECT 1 FROM car_categories) OR EXISTS (SELECT 1 FROM services)
       OR EXISTS (SELECT 1 FROM pg_sequences WHERE schemaname = current_schema() AND last_value IS NOT NULL)
    THEN
        RAISE EXCEPTION 'Для демоданных нужна чистая база с новыми счётчиками';
    END IF;
END;
$$;
