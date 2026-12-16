SET LOCAL TIME ZONE 'Europe/Moscow';
INSERT INTO branches (name, address, phone)
VALUES ('Центр', 'Москва', '100');
INSERT INTO employees (branch_id, full_name, phone, position)
VALUES (1, 'Иван', '101', 'Менеджер');
INSERT INTO car_categories (name, daily_price)
VALUES ('Эконом', 2000);
INSERT INTO cars (branch_id, category_id, brand, model, plate_number, production_year, mileage)
VALUES (1, 1, 'Kia', 'Rio', 'А123ВС77', 2021, 100);
INSERT INTO customers (full_name, phone)
VALUES ('Анна', '102');
INSERT INTO bookings (car_id, customer_id, start_date, end_date, agreed_daily_price)
VALUES (1, 1, CURRENT_DATE, CURRENT_DATE + 2, 2000);

DO $$
DECLARE
    rental INTEGER;
BEGIN
    BEGIN
        PERFORM issue_car(1, 1, 100);
        RAISE EXCEPTION 'Удалось выдать машину без прав';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'На дату выдачи нет действующих прав' THEN
            RAISE;
        END IF;
    END;

    INSERT INTO driver_licenses (customer_id, license_number, issue_date, expiry_date)
    VALUES (1, 'TEST', CURRENT_DATE - 10, CURRENT_DATE + 10);

    BEGIN
        PERFORM issue_car(1, 1, 90);
        RAISE EXCEPTION 'Удалось уменьшить пробег';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Пробег не может уменьшаться' THEN
            RAISE;
        END IF;
    END;

    IF EXISTS (SELECT 1 FROM rentals) OR EXISTS (SELECT 1 FROM inspections)
        OR (SELECT status FROM bookings WHERE id = 1) <> 'confirmed'
        OR (SELECT mileage FROM cars WHERE id = 1) <> 100 THEN
        RAISE EXCEPTION 'Ошибка отката выдачи';
    END IF;

    rental := issue_car(1, 1, 105);
    IF NOT EXISTS (SELECT 1 FROM rentals WHERE id = rental AND booking_id = 1)
        OR NOT EXISTS (SELECT 1 FROM inspections WHERE rental_id = rental AND inspection_type = 'pickup')
        OR (SELECT status FROM bookings WHERE id = 1) <> 'fulfilled'
        OR (SELECT mileage FROM cars WHERE id = 1) <> 105 THEN
        RAISE EXCEPTION 'Ошибка выдачи';
    END IF;
    RAISE NOTICE 'Выдача и откат проверены';
END;
$$;
