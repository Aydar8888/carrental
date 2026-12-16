BEGIN;
SET LOCAL ROLE rental_app;
DO $$
DECLARE
    vehicle INTEGER;
    staff INTEGER;
    client INTEGER;
    rate NUMERIC;
    bid INTEGER;
    rid INTEGER;
    total NUMERIC;
    today DATE := CURRENT_DATE;
BEGIN
    SELECT customer_id INTO STRICT client FROM driver_licenses
    WHERE today BETWEEN issue_date AND expiry_date
    LIMIT 1;
    SELECT id INTO STRICT staff FROM employees
    LIMIT 1;
    SELECT daily_price INTO STRICT rate FROM car_categories
    ORDER BY id
    LIMIT 1;
    INSERT INTO cars (branch_id, category_id, brand, model, plate_number, production_year, mileage)
    SELECT branch_id, (SELECT MIN(id) FROM car_categories), 'Test', 'Price', 'PR' || txid_current(), 2022, 0
    FROM employees
    WHERE id = staff
    RETURNING id INTO vehicle;
    BEGIN
        PERFORM book_with_tariff(client, vehicle, today, today + 6, '{}', 'office', 'week');
        RAISE EXCEPTION 'Короткая бронь получила скидку';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Минимальный срок%' THEN
            RAISE;
        END IF;
    END;
    bid := book_with_tariff(client, vehicle, today, today + 7, '{}', 'office', 'week');
    rate := ROUND(rate * 0.9, 2);
    rid := issue_with_deposit(bid, staff, 0, NULL, 5000);
    INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
        VALUES (vehicle, today + 11, today + 12, 'Test', 0);
    PERFORM book_car(client, vehicle, today + 9, today + 10);
    BEGIN
        PERFORM extend_rental(rid, today + 7, today + 12);
        RAISE EXCEPTION 'Пропущено ТО';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Продление пересекается с ТО' THEN
            RAISE;
        END IF;
    END;
    BEGIN
        PERFORM extend_rental(rid, today + 7, today + 10);
        RAISE EXCEPTION 'Пропущена бронь';
    EXCEPTION WHEN exclusion_violation THEN NULL;
    END;
    IF extend_rental(rid, today + 7, today + 9) IS DISTINCT FROM rate * 2 THEN
        RAISE EXCEPTION 'Неверная доплата';
    END IF;
    IF (
        SELECT base_amount FROM booking_prices
        WHERE booking_id = bid
        ORDER BY id DESC
        LIMIT 1
    ) IS DISTINCT FROM rate * 9 THEN
        RAISE EXCEPTION 'Неверная история';
    END IF;
    total := return_car(rid, staff, 100, 300, 'Test');
    IF total IS DISTINCT FROM rate * 9 + 300 THEN
        RAISE EXCEPTION 'Неверный счёт';
    END IF;
    BEGIN
        PERFORM refund_deposit(rid);
        RAISE EXCEPTION 'Возврат до оплаты';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Нет оплаченной%' THEN
            RAISE;
        END IF;
    END;
    PERFORM pay_rental(rid, total, 'card');
    IF refund_deposit(rid) IS DISTINCT FROM 5000 THEN
        RAISE EXCEPTION 'Неверный залог';
    END IF;
    BEGIN
        PERFORM refund_deposit(rid);
        RAISE EXCEPTION 'Повторный возврат';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM NOT LIKE 'Нет оплаченной%' THEN
            RAISE;
        END IF;
    END;
    RAISE NOTICE 'OK: rental %, deposit 5000', total;
END;
$$;
ROLLBACK;
