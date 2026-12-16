CREATE OR REPLACE FUNCTION reschedule_booking(
    p_id INTEGER, expected_start DATE, expected_end DATE, new_start DATE, new_end DATE
) RETURNS INTEGER LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    current_booking bookings%ROWTYPE;
BEGIN
    SELECT * INTO current_booking FROM bookings
    WHERE id = p_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Бронь не найдена';
    END IF;
    IF current_booking.status <> 'confirmed' THEN
        RAISE EXCEPTION 'Перенести можно только подтверждённую бронь';
    END IF;
    IF (current_booking.start_date, current_booking.end_date)
        IS DISTINCT FROM (expected_start, expected_end) THEN
        RAISE EXCEPTION 'Даты уже изменены. Обновите бронь';
    END IF;
    IF new_start < CURRENT_DATE OR new_end <= new_start THEN
        RAISE EXCEPTION 'Недопустимые даты переноса';
    END IF;
    UPDATE bookings
    SET start_date = new_start, end_date = new_end
    WHERE id = p_id;
    RETURN p_id;
END;
$$;
REVOKE EXECUTE ON FUNCTION reschedule_booking(INTEGER, DATE, DATE, DATE, DATE) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION reschedule_booking(INTEGER, DATE, DATE, DATE, DATE) TO rental_app;

CREATE OR REPLACE VIEW booking_events AS
SELECT id, entity_id AS booking_id, changed_at, operation,
       old_data ->> 'status' AS old_status, new_data ->> 'status' AS new_status,
       old_data ->> 'start_date' AS old_start, old_data ->> 'end_date' AS old_end,
       new_data ->> 'start_date' AS new_start, new_data ->> 'end_date' AS new_end
FROM audit_log
WHERE entity = 'bookings';
GRANT SELECT ON booking_events TO rental_app;

CREATE INDEX IF NOT EXISTS booking_event_lookup ON audit_log (entity_id, id)
WHERE entity = 'bookings';
