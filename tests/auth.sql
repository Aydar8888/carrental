BEGIN;
SET LOCAL ROLE rental_app;
DO $$
DECLARE
    actor INTEGER;
    staff INTEGER;
    home INTEGER;
    other INTEGER;
    client INTEGER;
    booking INTEGER;
BEGIN
    SELECT id INTO STRICT client FROM customers
    ORDER BY id
    LIMIT 1;
    SELECT id INTO STRICT home FROM cars
    ORDER BY id
    LIMIT 1;
    SELECT id INTO STRICT other FROM cars
    WHERE branch_id <> (SELECT branch_id FROM cars WHERE id = home)
    LIMIT 1;
    INSERT INTO employees (branch_id, full_name, phone, position)
        SELECT branch_id, 'Test', '+70000000000', 'Manager' FROM cars
        WHERE id = home
        RETURNING id INTO staff;
    INSERT INTO accounts (username, password_hash, role, employee_id)
        VALUES ('test_' || txid_current(), 'invalid', 'manager', staff)
        RETURNING id INTO actor;
    PERFORM set_config('rental.actor', actor::TEXT, TRUE);
    BEGIN
        PERFORM book_car(client, other, CURRENT_DATE + 4000, CURRENT_DATE + 4001);
        RAISE EXCEPTION 'Разрешена чужая бронь';
    EXCEPTION WHEN insufficient_privilege THEN
        IF SQLERRM <> 'Другой филиал' THEN
            RAISE;
        END IF;
    END;
    booking := book_car(client, home, CURRENT_DATE + 4000, CURRENT_DATE + 4001);
    IF NOT EXISTS (SELECT 1 FROM account_actions WHERE actor_id = actor AND entity = 'bookings'
                   AND entity_id = booking AND operation = 'INSERT')
    THEN
        RAISE EXCEPTION 'Нет записи аудита';
    END IF;
    PERFORM cancel_booking(booking);
END;
$$;
ROLLBACK;
