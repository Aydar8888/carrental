CREATE TABLE audit_log (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    changed_by TEXT NOT NULL DEFAULT session_user,
    entity TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    operation TEXT NOT NULL,
    old_data JSONB,
    new_data JSONB
);

CREATE FUNCTION record_change() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO audit_log (entity, entity_id, operation, old_data, new_data)
    VALUES (TG_TABLE_NAME, COALESCE(NEW.id, OLD.id), TG_OP, to_jsonb(OLD), to_jsonb(NEW));
    RETURN NULL;
END;
$$;

CREATE TRIGGER booking_history AFTER INSERT OR UPDATE OR DELETE ON bookings
FOR EACH ROW EXECUTE FUNCTION record_change();

CREATE TRIGGER rental_history AFTER INSERT OR UPDATE OR DELETE ON rentals
FOR EACH ROW EXECUTE FUNCTION record_change();

CREATE FUNCTION check_schedule() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM cars WHERE id = NEW.car_id FOR UPDATE;

    IF TG_TABLE_NAME = 'bookings' THEN
        IF EXISTS (
            SELECT 1 FROM maintenance
            WHERE car_id = NEW.car_id
              AND start_date < NEW.end_date
              AND end_date > NEW.start_date
        ) THEN
            RAISE EXCEPTION 'Машина занята обслуживанием';
        END IF;
    ELSE
        IF EXISTS (
            SELECT 1 FROM bookings
            WHERE car_id = NEW.car_id
              AND status <> 'cancelled'
              AND start_date < NEW.end_date
              AND end_date > NEW.start_date
        ) THEN
            RAISE EXCEPTION 'Обслуживание пересекается с бронью';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

ALTER TABLE maintenance ADD CONSTRAINT no_overlapping_maintenance
    EXCLUDE USING gist (car_id WITH =, daterange(start_date, end_date, '[)') WITH &&);

CREATE TRIGGER check_booking_dates
BEFORE INSERT OR UPDATE ON bookings
FOR EACH ROW
WHEN (NEW.status = 'confirmed')
EXECUTE FUNCTION check_schedule();

CREATE TRIGGER check_service_dates BEFORE INSERT OR UPDATE ON maintenance
FOR EACH ROW EXECUTE FUNCTION check_schedule();

CREATE FUNCTION book_car(p_customer INTEGER, p_car INTEGER, p_start DATE, p_end DATE,
                         p_services INTEGER[] DEFAULT '{}', p_channel TEXT DEFAULT 'office')
RETURNS INTEGER LANGUAGE plpgsql AS $$
DECLARE
    result_id INTEGER;
    selected_count INTEGER;
BEGIN
    INSERT INTO bookings (customer_id, car_id, start_date, end_date, agreed_daily_price, channel)
    SELECT p_customer, c.id, p_start, p_end, cat.daily_price, p_channel
    FROM cars c
    JOIN car_categories cat ON c.category_id = cat.id
    WHERE c.id = p_car
    RETURNING id INTO result_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Автомобиль не найден';
    END IF;

    INSERT INTO booking_services (booking_id, service_id, agreed_price)
    SELECT result_id, id, price FROM services
    WHERE id = ANY(p_services);
    GET DIAGNOSTICS selected_count = ROW_COUNT;
    IF cardinality(p_services) <> selected_count THEN
        RAISE EXCEPTION 'Неизвестная или повторная услуга';
    END IF;
    RETURN result_id;
END;
$$;

CREATE FUNCTION cancel_booking(p_id INTEGER) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
    UPDATE bookings
    SET status = 'cancelled'
    WHERE id = p_id AND status = 'confirmed';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Нет активной брони';
    END IF;
END;
$$;

CREATE FUNCTION pay_rental(p_id INTEGER, p_amount NUMERIC, p_method TEXT)
RETURNS INTEGER LANGUAGE sql AS $$
    INSERT INTO payments (rental_id, amount, payment_method)
    VALUES (p_id, p_amount, p_method)
    RETURNING id;
$$;
