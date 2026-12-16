ALTER TABLE payments ALTER COLUMN paid_at SET DEFAULT statement_timestamp();

CREATE FUNCTION rental_total(p_rental_id INTEGER) RETURNS NUMERIC
LANGUAGE sql STABLE AS $$
    SELECT
        (booking.end_date - booking.start_date) * booking.agreed_daily_price
        + COALESCE((
            SELECT SUM(agreed_price)
            FROM booking_services
            WHERE booking_id = booking.id
        ), 0)
        + rental.late_fee
        + inspection.damage_fee
    FROM rentals AS rental
    JOIN bookings AS booking ON booking.id = rental.booking_id
    JOIN inspections AS inspection ON inspection.rental_id = rental.id
    WHERE rental.id = p_rental_id
      AND rental.returned_at IS NOT NULL
      AND inspection.inspection_type = 'return';
$$;

CREATE FUNCTION return_car(
    p_rental_id INTEGER,
    p_employee_id INTEGER,
    p_mileage INTEGER,
    p_damage_fee NUMERIC DEFAULT 0,
    p_description TEXT DEFAULT NULL
) RETURNS NUMERIC
LANGUAGE plpgsql AS $$
DECLARE
    b bookings%ROWTYPE;
    return_time TIMESTAMPTZ := statement_timestamp();
    late_days INTEGER;
BEGIN
    SELECT booking.* INTO b
    FROM rentals r
    JOIN bookings booking ON booking.id = r.booking_id
    WHERE r.id = p_rental_id AND r.returned_at IS NULL
    FOR UPDATE OF r;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'Аренда не найдена или автомобиль уже возвращён';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM inspections
        WHERE rental_id = p_rental_id AND inspection_type = 'pickup'
    ) THEN
        RAISE EXCEPTION 'Нет осмотра при выдаче';
    END IF;

    late_days := GREATEST(0, (return_time AT TIME ZONE 'Europe/Moscow')::DATE - b.end_date);

    UPDATE rentals
    SET returned_at = return_time, late_fee = late_days * b.agreed_daily_price
    WHERE id = p_rental_id;

    INSERT INTO inspections (rental_id, employee_id, inspection_type, inspected_at,
                             mileage, damage_fee, description)
    VALUES (p_rental_id, p_employee_id, 'return', return_time,
            p_mileage, p_damage_fee, p_description);

    RETURN rental_total(p_rental_id);
END;
$$;

CREATE FUNCTION check_payment() RETURNS TRIGGER
LANGUAGE plpgsql AS $$
DECLARE
    total NUMERIC := rental_total(NEW.rental_id);
BEGIN
    IF total IS NULL THEN
        RAISE EXCEPTION 'Сначала оформите возврат автомобиля';
    END IF;
    IF NEW.paid_at < (SELECT returned_at FROM rentals WHERE id = NEW.rental_id) THEN
        RAISE EXCEPTION 'Дата платежа раньше возврата';
    END IF;
    IF NEW.amount <> total THEN
        RAISE EXCEPTION 'Неверная сумма платежа. К оплате %', total;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER before_payment
BEFORE INSERT OR UPDATE ON payments
FOR EACH ROW EXECUTE FUNCTION check_payment();
