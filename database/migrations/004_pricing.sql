CREATE TABLE IF NOT EXISTS tariffs (
    code TEXT PRIMARY KEY,
    min_days INTEGER NOT NULL CHECK (min_days >= 1),
    discount_pct INTEGER NOT NULL CHECK (discount_pct BETWEEN 0 AND 99)
);
INSERT INTO tariffs
VALUES ('standard', 1, 0), ('week', 7, 10), ('month', 30, 20)
ON CONFLICT DO NOTHING;

ALTER TABLE bookings
    ADD COLUMN IF NOT EXISTS tariff TEXT NOT NULL DEFAULT 'standard' REFERENCES tariffs (code),
    ADD COLUMN IF NOT EXISTS min_days INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS discount_pct INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS original_rate NUMERIC(10, 2);

CREATE OR REPLACE FUNCTION enforce_min_days() RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.end_date - NEW.start_date < NEW.min_days THEN
        RAISE EXCEPTION 'Минимальный срок тарифа — % суток', NEW.min_days;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER tariff_duration BEFORE INSERT OR UPDATE ON bookings
FOR EACH ROW EXECUTE FUNCTION enforce_min_days();

CREATE OR REPLACE FUNCTION book_with_tariff(
    customer INTEGER, vehicle INTEGER, starts DATE, ends DATE, extras INTEGER[], source TEXT, plan TEXT
) RETURNS INTEGER LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    t tariffs%ROWTYPE;
    result INTEGER;
BEGIN
    SELECT * INTO t FROM tariffs
    WHERE code = plan;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Тариф не найден';
    END IF;
    result := book_car(customer, vehicle, starts, ends, extras, source);
    IF plan <> 'standard' THEN
        UPDATE bookings
        SET tariff = t.code,
            min_days = t.min_days,
            discount_pct = t.discount_pct,
            original_rate = agreed_daily_price,
            agreed_daily_price = ROUND(agreed_daily_price * (100 - t.discount_pct) / 100, 2)
        WHERE id = result;
    END IF;
    RETURN result;
END;
$$;

ALTER TABLE rentals
    ADD COLUMN IF NOT EXISTS deposit NUMERIC(10, 2) NOT NULL DEFAULT 0
        CHECK (deposit >= 0 AND deposit <> 'NaN'),
    ADD COLUMN IF NOT EXISTS refunded_at TIMESTAMPTZ;

CREATE OR REPLACE FUNCTION issue_with_deposit(
    booking INTEGER, staff INTEGER, km INTEGER, notes TEXT, amount NUMERIC
) RETURNS INTEGER LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    result INTEGER;
BEGIN
    result := issue_car(booking, staff, km, notes);
    IF amount <> 0 THEN
        UPDATE rentals
        SET deposit = amount WHERE id = result;
    END IF;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION refund_deposit(rid INTEGER) RETURNS NUMERIC
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    result NUMERIC;
BEGIN
    UPDATE rentals
    SET refunded_at = clock_timestamp()
    WHERE id = rid AND returned_at IS NOT NULL AND deposit > 0 AND refunded_at IS NULL
      AND EXISTS (SELECT 1 FROM payments WHERE rental_id = rid)
    RETURNING deposit INTO result;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Нет оплаченной аренды с невозвращённым залогом';
    END IF;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION extend_rental(rid INTEGER, expected_end DATE, new_end DATE)
RETURNS NUMERIC LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    bid INTEGER;
    b bookings%ROWTYPE;
BEGIN
    SELECT booking_id INTO bid FROM rentals
    WHERE id = rid AND returned_at IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Нет открытой аренды';
    END IF;
    SELECT * INTO STRICT b FROM bookings
    WHERE id = bid FOR UPDATE;
    IF b.end_date IS DISTINCT FROM expected_end OR new_end <= b.end_date THEN
        RAISE EXCEPTION 'Обновите текущую дату и укажите более позднюю дату возврата';
    END IF;
    IF b.end_date < CURRENT_DATE THEN
        RAISE EXCEPTION 'Просроченную аренду продлить нельзя';
    END IF;
    PERFORM 1 FROM cars WHERE id = b.car_id FOR UPDATE;
    IF EXISTS (
        SELECT 1 FROM maintenance
        WHERE car_id = b.car_id
          AND start_date < new_end
          AND end_date > b.end_date
    ) THEN
        RAISE EXCEPTION 'Продление пересекается с ТО';
    END IF;
    UPDATE bookings
    SET end_date = new_end
    WHERE id = bid;
    RETURN (new_end - b.end_date) * b.agreed_daily_price;
END;
$$;

CREATE OR REPLACE VIEW booking_details AS
SELECT b.id AS booking_id, b.customer_id, u.full_name, c.branch_id, c.id AS car_id,
       c.plate_number, c.brand, c.model, b.start_date, b.end_date, b.status, b.channel,
       b.agreed_daily_price * (b.end_date - b.start_date) AS base_amount,
       b.tariff, b.discount_pct, b.agreed_daily_price,
       COALESCE(b.original_rate, b.agreed_daily_price) AS original_rate
FROM bookings b
JOIN customers u ON u.id = b.customer_id
JOIN cars c ON c.id = b.car_id;

GRANT SELECT ON tariffs TO rental_app;
REVOKE EXECUTE ON FUNCTION book_with_tariff(INTEGER, INTEGER, DATE, DATE, INTEGER[], TEXT, TEXT),
    issue_with_deposit(INTEGER, INTEGER, INTEGER, TEXT, NUMERIC), refund_deposit(INTEGER),
    extend_rental(INTEGER, DATE, DATE) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION book_with_tariff(INTEGER, INTEGER, DATE, DATE, INTEGER[], TEXT, TEXT),
    issue_with_deposit(INTEGER, INTEGER, INTEGER, TEXT, NUMERIC), refund_deposit(INTEGER),
    extend_rental(INTEGER, DATE, DATE) TO rental_app;

CREATE OR REPLACE FUNCTION return_car(
    p_rental_id INTEGER,
    p_employee_id INTEGER,
    p_mileage INTEGER,
    p_damage_fee NUMERIC DEFAULT 0,
    p_description TEXT DEFAULT NULL
) RETURNS NUMERIC
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    b bookings%ROWTYPE;
    return_time TIMESTAMPTZ := statement_timestamp();
    late_days INTEGER;
BEGIN
    PERFORM 1 FROM rentals WHERE id = p_rental_id FOR UPDATE;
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

CREATE OR REPLACE VIEW booking_prices AS
WITH changes AS (
    SELECT
        id,
        entity_id AS booking_id,
        changed_at,
        operation,
        COALESCE(new_data ->> 'tariff', 'standard') AS tariff,
        (new_data ->> 'agreed_daily_price')::NUMERIC AS daily_rate,
        (old_data ->> 'agreed_daily_price')::NUMERIC AS previous_rate,
        (new_data ->> 'end_date')::DATE - (new_data ->> 'start_date')::DATE AS days,
        (old_data ->> 'end_date')::DATE - (old_data ->> 'start_date')::DATE AS previous_days
    FROM audit_log
    WHERE entity = 'bookings' AND new_data IS NOT NULL
)
SELECT id, booking_id, changed_at, tariff, daily_rate, days * daily_rate AS base_amount
FROM changes
WHERE operation = 'INSERT'
   OR previous_rate IS DISTINCT FROM daily_rate
   OR previous_days <> days;

GRANT SELECT ON booking_prices TO rental_app;
