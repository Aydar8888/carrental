DO $$
BEGIN
    IF (SELECT COUNT(*) FROM customers) <> 2 OR
       NOT EXISTS (SELECT 1 FROM customers WHERE full_name = 'Импорт' AND phone = '+79012345678') THEN
        RAISE EXCEPTION 'Ошибка импорта';
    END IF;
END;
$$;
