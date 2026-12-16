DO $$
BEGIN
    IF current_schema() <> 'return_test' OR to_regclass('return_test.rentals') IS NULL THEN
        RAISE EXCEPTION 'Используйте make test-return';
    END IF;
END;
$$;
UPDATE bookings SET start_date = CURRENT_DATE - 3, end_date = CURRENT_DATE - 1;
UPDATE rentals SET issued_at = CURRENT_TIMESTAMP - INTERVAL '3 days';
UPDATE inspections SET inspected_at = CURRENT_TIMESTAMP - INTERVAL '3 days';
INSERT INTO services (name, price)
VALUES ('Кресло', 600);
INSERT INTO booking_services
VALUES (1, 1, 500);

DO $$
DECLARE
    rid INTEGER := (SELECT id FROM rentals WHERE booking_id = 1);
    total NUMERIC;
BEGIN
    BEGIN
        INSERT INTO payments (rental_id, amount, payment_method)
        VALUES (rid, 6800, 'card');
        RAISE EXCEPTION 'Принята оплата до возврата';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Сначала оформите возврат автомобиля' THEN
            RAISE;
        END IF;
    END;

    BEGIN
        PERFORM return_car(rid, 1, 90);
        RAISE EXCEPTION 'Принят неверный пробег';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Пробег не может уменьшаться' THEN
            RAISE;
        END IF;
    END;
    IF EXISTS (SELECT 1 FROM rentals WHERE returned_at IS NOT NULL OR late_fee <> 0)
        OR EXISTS (SELECT 1 FROM inspections WHERE inspection_type = 'return')
        OR (SELECT mileage FROM cars WHERE id = 1) <> 105 THEN
        RAISE EXCEPTION 'Возврат не откатился';
    END IF;

    total := return_car(rid, 1, 200, 300, 'Царапина');
    IF total IS DISTINCT FROM 6800 OR (SELECT mileage FROM cars WHERE id = 1) <> 200 THEN
        RAISE EXCEPTION 'Ошибка возврата, сумма %', total;
    END IF;
    BEGIN
        PERFORM return_car(rid, 1, 201);
        RAISE EXCEPTION 'Повторный возврат принят';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Аренда не найдена или автомобиль уже возвращён' THEN
            RAISE;
        END IF;
    END;
    BEGIN
        INSERT INTO payments (rental_id, amount, payment_method)
        VALUES (rid, 6799, 'cash');
        RAISE EXCEPTION 'Принята неполная оплата';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Неверная сумма платежа%' THEN
            RAISE;
        END IF;
    END;
    INSERT INTO payments (rental_id, amount, payment_method)
    VALUES (rid, total, 'card');
    BEGIN
        INSERT INTO payments (rental_id, amount, payment_method)
        VALUES (rid, total, 'card');
        RAISE EXCEPTION 'Повторная оплата принята';
    EXCEPTION WHEN unique_violation THEN NULL;
    END;
END;
$$;
