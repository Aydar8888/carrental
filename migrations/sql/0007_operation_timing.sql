-- Фактические аренды одной машины не могут пересекаться.
ALTER TABLE public.rentals ADD CONSTRAINT ex_rentals_car_actual_period
EXCLUDE USING gist (car_id WITH =, tstzrange(issued_at, returned_at, '[)') WITH &&);
DROP INDEX public.ix_rentals_car_actual_period;

ALTER TABLE public.payments ALTER COLUMN posted_at SET DEFAULT clock_timestamp();

CREATE OR REPLACE FUNCTION rental_ops.issue_rental(
    p_booking bigint, p_license bigint, p_employee bigint,
    p_issued_at timestamptz, p_mileage integer, p_notes text DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    booking public.bookings;
    car public.cars;
    car_id bigint;
    rental_id bigint;
    days numeric;
    base_amount numeric;
    service_amount numeric;
    discount_amount numeric;
BEGIN
    SELECT b.car_id INTO car_id FROM public.bookings AS b WHERE b.id = p_booking;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'booking_not_found';
    END IF;
    -- Сначала блокируем машину, затем бронь. Проверки идут под блокировками.
    SELECT * INTO car FROM public.cars WHERE id = car_id FOR UPDATE;
    SELECT * INTO booking FROM public.bookings WHERE id = p_booking FOR UPDATE;
    IF NOT FOUND OR booking.car_id <> car_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'booking_not_found';
    END IF;
    PERFORM rental_ops.require_employee(p_employee, booking.branch_id);
    -- Фиксируем время выдачи после ожидания блокировки.
    p_issued_at := coalesce(p_issued_at, clock_timestamp());
    IF booking.status <> 'confirmed'
       OR p_issued_at < booking.starts_at OR p_issued_at >= booking.ends_at THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'booking_cannot_be_issued';
    END IF;
    IF car.status <> 'active' OR car.branch_id <> booking.branch_id
       OR EXISTS (SELECT FROM public.rentals AS r WHERE r.car_id = car.id AND r.returned_at IS NULL)
       OR EXISTS (SELECT FROM public.maintenance AS m WHERE m.car_id = car.id AND m.status = 'in_progress') THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_unavailable';
    END IF;

    PERFORM rental_ops.audit_actor('employee', p_employee);
    INSERT INTO public.rentals (booking_id, car_id, driver_license_id, issued_at)
    VALUES (booking.id, car.id, p_license, p_issued_at) RETURNING id INTO rental_id;
    INSERT INTO public.inspections (rental_id, employee_id, kind, inspected_at, mileage_km, condition_notes)
    VALUES (rental_id, p_employee, 'pickup', p_issued_at, p_mileage, p_notes);
    UPDATE public.cars SET mileage_km = p_mileage WHERE id = car.id;
    UPDATE public.bookings SET status = 'fulfilled' WHERE id = booking.id;

    days := ceil(extract(epoch FROM (booking.ends_at - booking.starts_at)) / 86400);
    base_amount := days * booking.daily_rate;
    SELECT days * coalesce(sum(bs.daily_rate), 0) INTO service_amount
    FROM public.booking_services AS bs WHERE bs.booking_id = booking.id;
    discount_amount := round((base_amount + service_amount) * booking.discount_pct / 100, 2);
    INSERT INTO public.rental_charges (rental_id, kind, amount)
    SELECT rental_id, item.kind, item.amount
    FROM (VALUES ('base', base_amount), ('services', service_amount), ('discount', discount_amount)) AS item(kind, amount)
    WHERE item.amount > 0;

    IF booking.deposit_amount > 0 THEN
        INSERT INTO public.payments (rental_id, employee_id, kind, amount, posted_at, operation_key)
        VALUES (rental_id, p_employee, 'deposit_received', booking.deposit_amount, p_issued_at, gen_random_uuid());
    END IF;
    RETURN rental_id;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.return_rental(
    p_rental bigint, p_employee bigint, p_returned_at timestamptz,
    p_mileage integer, p_notes text DEFAULT NULL, p_damage numeric DEFAULT 0
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    rental public.rentals;
    booking public.bookings;
    car_id bigint;
    late_amount numeric;
BEGIN
    SELECT r.car_id INTO car_id FROM public.rentals AS r WHERE r.id = p_rental;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'rental_not_found';
    END IF;
    PERFORM id FROM public.cars WHERE id = car_id FOR UPDATE;
    SELECT * INTO rental FROM public.rentals WHERE id = p_rental FOR UPDATE;
    IF NOT FOUND OR rental.car_id <> car_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'rental_not_found';
    END IF;
    SELECT * INTO booking FROM public.bookings WHERE id = rental.booking_id;
    PERFORM rental_ops.require_employee(p_employee, booking.branch_id);
    IF rental.returned_at IS NOT NULL THEN
        RETURN rental.id;
    END IF;
    p_returned_at := coalesce(p_returned_at, clock_timestamp());
    IF NOT isfinite(p_returned_at) OR p_returned_at < rental.issued_at
       OR p_damage IS NULL OR p_damage NOT BETWEEN 0 AND 9999999999.99 OR p_damage <> round(p_damage, 2) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_return_input';
    END IF;

    PERFORM rental_ops.audit_actor('employee', p_employee);
    INSERT INTO public.inspections (rental_id, employee_id, kind, inspected_at, mileage_km, condition_notes)
    VALUES (rental.id, p_employee, 'return', p_returned_at, p_mileage, p_notes);
    UPDATE public.cars SET mileage_km = p_mileage WHERE id = rental.car_id;
    UPDATE public.rentals SET returned_at = p_returned_at WHERE id = rental.id;

    late_amount := greatest(0, ceil(extract(epoch FROM (p_returned_at - booking.ends_at)) / 86400))
        * booking.late_daily_rate;
    IF late_amount > 0 THEN
        INSERT INTO public.rental_charges (rental_id, kind, amount)
        VALUES (rental.id, 'late_fee', late_amount);
    END IF;
    IF p_damage > 0 THEN
        INSERT INTO public.rental_charges (rental_id, kind, amount, note)
        VALUES (rental.id, 'damage', p_damage, p_notes);
    END IF;
    RETURN rental.id;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.close_rental(p_rental bigint, p_employee bigint, p_closed_at timestamptz)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    rental public.rentals;
    branch_id bigint;
    balance record;
BEGIN
    SELECT * INTO rental FROM public.rentals WHERE id = p_rental FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'rental_not_found';
    END IF;
    SELECT b.branch_id INTO branch_id FROM public.bookings AS b WHERE b.id = rental.booking_id;
    PERFORM rental_ops.require_employee(p_employee, branch_id);
    IF rental.closed_at IS NOT NULL THEN
        RETURN rental.id;
    END IF;
    p_closed_at := coalesce(p_closed_at, clock_timestamp());
    IF rental.returned_at IS NULL OR NOT isfinite(p_closed_at)
       OR p_closed_at < rental.returned_at
       OR NOT EXISTS (SELECT FROM public.inspections WHERE rental_id = rental.id AND kind = 'return')
       OR NOT EXISTS (SELECT FROM public.rental_charges WHERE rental_id = rental.id AND kind = 'base') THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'rental_return_incomplete';
    END IF;
    IF EXISTS (SELECT FROM public.payments WHERE rental_id = rental.id AND posted_at > p_closed_at) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'closure_precedes_payment';
    END IF;
    SELECT * INTO balance FROM rental_ops.rental_balance(rental.id);
    IF balance.rental_due <> 0 OR balance.deposit_due <> 0 THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'rental_balance_not_settled';
    END IF;
    PERFORM rental_ops.audit_actor('employee', p_employee);
    UPDATE public.rentals SET closed_at = p_closed_at WHERE id = rental.id;
    RETURN rental.id;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.change_maintenance(
    p_maintenance bigint, p_employee bigint, p_action text,
    p_at timestamptz DEFAULT NULL, p_mileage integer DEFAULT NULL, p_cost numeric DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    service_job public.maintenance;
    car public.cars;
    car_id bigint;
BEGIN
    SELECT m.car_id INTO car_id FROM public.maintenance AS m WHERE m.id = p_maintenance;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'maintenance_not_found';
    END IF;
    SELECT * INTO car FROM public.cars WHERE id = car_id FOR UPDATE;
    SELECT * INTO service_job FROM public.maintenance WHERE id = p_maintenance FOR UPDATE;
    IF NOT FOUND OR service_job.car_id <> car_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'maintenance_not_found';
    END IF;
    PERFORM rental_ops.require_employee(p_employee, car.branch_id);
    p_at := coalesce(p_at, clock_timestamp());
    CASE p_action
        WHEN 'start' THEN
            IF service_job.status <> 'planned' OR car.status <> 'active'
               OR NOT isfinite(p_at) OR p_at < service_job.starts_at THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_cannot_start';
            END IF;
            UPDATE public.maintenance SET status = 'in_progress', started_at = p_at WHERE id = service_job.id;
        WHEN 'complete' THEN
            IF service_job.status <> 'in_progress' OR NOT isfinite(p_at)
               OR p_at < service_job.started_at OR p_cost IS NULL
               OR p_cost NOT BETWEEN 0 AND 9999999999.99 OR p_cost <> round(p_cost, 2) THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_cannot_complete';
            END IF;
            PERFORM rental_ops.audit_actor('employee', p_employee);
            UPDATE public.maintenance SET status = 'completed', completed_at = p_at,
                completed_mileage_km = p_mileage, cost_amount = p_cost WHERE id = service_job.id;
            UPDATE public.cars SET mileage_km = p_mileage WHERE id = car.id;
        WHEN 'cancel' THEN
            IF service_job.status <> 'planned' THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_cannot_cancel';
            END IF;
            UPDATE public.maintenance SET status = 'cancelled' WHERE id = service_job.id;
        ELSE
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_maintenance_action';
    END CASE;
    RETURN service_job.id;
END;
$$;
