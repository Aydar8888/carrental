CREATE FUNCTION check_rental_start() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    b bookings%ROWTYPE;
    issue_day DATE := (NEW.issued_at AT TIME ZONE 'Europe/Moscow')::DATE;
BEGIN
    SELECT * INTO b FROM bookings
    WHERE id = NEW.booking_id FOR UPDATE;
    IF NOT FOUND OR b.status <> 'confirmed' THEN
        RAISE EXCEPTION 'Для выдачи нужна подтверждённая бронь';
    END IF;

    IF issue_day < b.start_date OR issue_day >= b.end_date THEN
        RAISE EXCEPTION 'Дата выдачи вне периода бронирования';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM driver_licenses
        WHERE customer_id = b.customer_id AND issue_day BETWEEN issue_date AND expiry_date
    ) THEN
        RAISE EXCEPTION 'На дату выдачи нет действующих прав';
    END IF;

    PERFORM 1 FROM cars WHERE id = b.car_id FOR UPDATE;

    IF EXISTS (
        SELECT 1 FROM rentals r
        JOIN bookings other ON other.id = r.booking_id
        WHERE other.car_id = b.car_id AND r.returned_at IS NULL
    ) THEN
        RAISE EXCEPTION 'Автомобиль ещё не вернули';
    END IF;

    IF EXISTS (
        SELECT 1 FROM maintenance
        WHERE car_id = b.car_id AND start_date < b.end_date AND end_date > issue_day
    ) THEN
        RAISE EXCEPTION 'На период аренды назначено обслуживание';
    END IF;

    RETURN NEW;
END;
$$;

CREATE TRIGGER before_rental_start
BEFORE INSERT ON rentals
FOR EACH ROW EXECUTE FUNCTION check_rental_start();

CREATE FUNCTION update_car_mileage() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    inspected_car INTEGER;
BEGIN
    SELECT b.car_id INTO inspected_car
    FROM rentals r
    JOIN bookings b ON b.id = r.booking_id
    WHERE r.id = NEW.rental_id;

    IF NOT EXISTS (
        SELECT 1 FROM employees e
        JOIN cars c ON c.branch_id = e.branch_id
        WHERE e.id = NEW.employee_id AND c.id = inspected_car
    ) THEN
        RAISE EXCEPTION 'Осмотр должен провести сотрудник филиала автомобиля';
    END IF;

    UPDATE cars
    SET mileage = NEW.mileage
    WHERE id = inspected_car AND mileage <= NEW.mileage;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Пробег не может уменьшаться';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER after_inspection
AFTER INSERT ON inspections
FOR EACH ROW EXECUTE FUNCTION update_car_mileage();

CREATE FUNCTION issue_car(
    p_booking_id INTEGER,
    p_employee_id INTEGER,
    p_mileage INTEGER,
    p_description TEXT DEFAULT NULL
) RETURNS INTEGER
LANGUAGE plpgsql AS $$
DECLARE
    new_rental_id INTEGER;
BEGIN
    INSERT INTO rentals (booking_id)
    VALUES (p_booking_id)
    RETURNING id INTO new_rental_id;

    INSERT INTO inspections (rental_id, employee_id, inspection_type, mileage, description)
    VALUES (new_rental_id, p_employee_id, 'pickup', p_mileage, p_description);

    UPDATE bookings
    SET status = 'fulfilled'
    WHERE id = p_booking_id;
    RETURN new_rental_id;
END;
$$;
