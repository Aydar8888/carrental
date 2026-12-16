BEGIN;
SET LOCAL ROLE rental_app;
DO $$
DECLARE
    car INTEGER;
    customer INTEGER;
    booking INTEGER;
BEGIN
    SELECT id INTO STRICT customer FROM customers
    ORDER BY id
    LIMIT 1;
    INSERT INTO cars (branch_id, category_id, brand, model, plate_number, production_year, mileage)
    SELECT branch_id, category_id, 'Test', 'Calendar', 'TEST' || txid_current(), 2020, 0
    FROM cars
    ORDER BY id
    LIMIT 1
    RETURNING id INTO STRICT car;
    booking := book_car(customer, car, CURRENT_DATE + 1, CURRENT_DATE + 3);
    INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
    VALUES (car, CURRENT_DATE + 6, CURRENT_DATE + 8, 'Test', 100);
    BEGIN
        PERFORM reschedule_booking(
            booking, CURRENT_DATE + 1, CURRENT_DATE + 3, CURRENT_DATE + 5, CURRENT_DATE + 7
        );
        RAISE EXCEPTION 'Пропущено пересечение с ТО';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Машина занята обслуживанием' THEN
            RAISE;
        END IF;
    END;
    PERFORM reschedule_booking(
        booking, CURRENT_DATE + 1, CURRENT_DATE + 3, CURRENT_DATE + 4, CURRENT_DATE + 6
    );
    BEGIN
        PERFORM reschedule_booking(
            booking, CURRENT_DATE + 1, CURRENT_DATE + 3, CURRENT_DATE + 9, CURRENT_DATE + 10
        );
        RAISE EXCEPTION 'Пропущено устаревшее изменение';
    EXCEPTION WHEN raise_exception THEN
        IF SQLERRM <> 'Даты уже изменены. Обновите бронь' THEN
            RAISE;
        END IF;
    END;
    IF (SELECT COUNT(*) FROM booking_events WHERE booking_id = booking) <> 2
       OR NOT EXISTS (SELECT 1 FROM bookings WHERE id = booking AND start_date = CURRENT_DATE + 4
                      AND end_date = CURRENT_DATE + 6) THEN
        RAISE EXCEPTION 'Неверная история переноса';
    END IF;
END;
$$;
ROLLBACK;
