DO $$
DECLARE
    customer INTEGER;
    booking INTEGER;
BEGIN
    INSERT INTO customers (full_name, phone)
    VALUES ('Тест', '10000000')
    RETURNING id INTO customer;
    UPDATE customers
    SET full_name = 'Новое имя'
    WHERE id = customer;
    IF (SELECT full_name FROM customers WHERE id = customer) IS DISTINCT FROM 'Новое имя' THEN
        RAISE EXCEPTION 'Ошибка изменения клиента';
    END IF;
    DELETE FROM customers WHERE id = customer;
    IF EXISTS (SELECT 1 FROM customers WHERE id = customer) THEN
        RAISE EXCEPTION 'Ошибка удаления';
    END IF;
    BEGIN
        PERFORM book_car(1, 1, CURRENT_DATE + 5, CURRENT_DATE + 7, ARRAY[1, 1]);
        RAISE EXCEPTION 'Удалось добавить услугу дважды';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Неизвестная или повторная услуга' THEN
            RAISE;
        END IF;
    END;

    booking := book_car(1, 1, CURRENT_DATE + 5, CURRENT_DATE + 7, ARRAY[1]);
    BEGIN
        PERFORM book_car(1, 1, CURRENT_DATE + 6, CURRENT_DATE + 8);
        RAISE EXCEPTION 'Принята пересекающаяся бронь';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    PERFORM cancel_booking(booking);
    PERFORM book_car(1, 1, CURRENT_DATE + 5, CURRENT_DATE + 7);
END;
$$;
