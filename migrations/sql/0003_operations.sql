CREATE FUNCTION rental_ops.create_booking(
    p_customer bigint, p_car bigint, p_tariff bigint,
    p_start timestamptz, p_end timestamptz,
    p_services bigint[] DEFAULT ARRAY[]::bigint[], p_discount numeric DEFAULT 0
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    car public.cars;
    tariff public.tariffs;
    booking_id bigint;
    service_count integer;
BEGIN
    IF p_start IS NULL OR p_end IS NULL OR NOT isfinite(p_start) OR NOT isfinite(p_end)
       OR p_start >= p_end OR p_discount IS NULL OR p_discount NOT BETWEEN 0 AND 100
       OR p_discount <> round(p_discount, 2) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_booking_input';
    END IF;
    IF p_services IS NULL OR cardinality(p_services) <> (
        SELECT count(DISTINCT service_id) FROM unnest(p_services) AS s(service_id)
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_service_selection';
    END IF;

    SELECT * INTO car FROM public.cars WHERE id = p_car FOR UPDATE;
    IF NOT FOUND OR car.status <> 'active' THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_unavailable';
    END IF;
    PERFORM id FROM public.branches WHERE id = car.branch_id AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'branch_unavailable';
    END IF;
    SELECT * INTO tariff FROM public.tariffs
    WHERE id = p_tariff AND is_active AND category_id = car.category_id FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'tariff_unavailable';
    END IF;

    PERFORM rental_ops.audit_actor('customer', p_customer);
    INSERT INTO public.bookings (
        customer_id, car_id, branch_id, tariff_id, starts_at, ends_at, status,
        daily_rate, deposit_amount, late_daily_rate, discount_pct
    ) VALUES (
        p_customer, car.id, car.branch_id, tariff.id, p_start, p_end, 'confirmed',
        tariff.daily_rate, tariff.deposit_amount, tariff.late_daily_rate, p_discount
    ) RETURNING id INTO booking_id;

    INSERT INTO public.booking_services (booking_id, service_id, daily_rate)
    SELECT booking_id, id, daily_rate FROM public.services WHERE id = ANY(p_services) AND is_active;
    GET DIAGNOSTICS service_count = ROW_COUNT;
    IF service_count <> cardinality(p_services) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'service_unavailable';
    END IF;
    RETURN booking_id;
END;
$$;

CREATE FUNCTION rental_ops.change_booking(
    p_booking bigint, p_customer bigint, p_action text, p_new_end timestamptz DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    booking public.bookings;
    car_id bigint;
BEGIN
    SELECT b.car_id INTO car_id FROM public.bookings AS b WHERE b.id = p_booking;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'booking_not_found';
    END IF;
    PERFORM id FROM public.cars WHERE id = car_id FOR UPDATE;
    SELECT * INTO booking FROM public.bookings WHERE id = p_booking FOR UPDATE;
    IF NOT FOUND OR booking.car_id <> car_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'booking_not_found';
    END IF;
    IF p_action IS DISTINCT FROM 'expire' AND p_customer IS DISTINCT FROM booking.customer_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'booking_not_authorized';
    END IF;
    IF booking.status <> 'confirmed' THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'booking_not_confirmed';
    END IF;

    CASE p_action
        WHEN 'extend' THEN
            IF p_new_end IS NULL OR NOT isfinite(p_new_end) OR p_new_end <= booking.ends_at
               OR statement_timestamp() >= booking.ends_at THEN
                RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_booking_extension';
            END IF;
            PERFORM rental_ops.audit_actor('customer', p_customer);
            UPDATE public.bookings SET ends_at = p_new_end WHERE id = booking.id;
        WHEN 'cancel' THEN
            PERFORM rental_ops.audit_actor('customer', p_customer);
            UPDATE public.bookings SET status = 'cancelled' WHERE id = booking.id;
        WHEN 'expire' THEN
            IF statement_timestamp() < booking.ends_at THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'booking_has_not_ended';
            END IF;
            UPDATE public.bookings SET status = 'expired' WHERE id = booking.id;
        ELSE
            RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_booking_action';
    END CASE;
    RETURN booking.id;
END;
$$;

CREATE FUNCTION rental_ops.issue_rental(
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
    SELECT * INTO car FROM public.cars WHERE id = car_id FOR UPDATE;
    SELECT * INTO booking FROM public.bookings WHERE id = p_booking FOR UPDATE;
    IF NOT FOUND OR booking.car_id <> car_id THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'booking_not_found';
    END IF;
    PERFORM rental_ops.require_employee(p_employee, booking.branch_id);
    IF booking.status <> 'confirmed' OR p_issued_at IS NULL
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

CREATE FUNCTION rental_ops.return_rental(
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
    IF p_returned_at IS NULL OR NOT isfinite(p_returned_at) OR p_returned_at < rental.issued_at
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

CREATE FUNCTION rental_ops.register_payment(
    p_rental bigint, p_employee bigint, p_kind text, p_amount numeric,
    p_key uuid, p_original bigint DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    rental public.rentals;
    existing_payment public.payments;
    original_payment public.payments;
    branch_id bigint;
    refunded numeric;
    payment_id bigint;
BEGIN
    SELECT * INTO rental FROM public.rentals WHERE id = p_rental FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'rental_not_found';
    END IF;
    SELECT b.branch_id INTO branch_id FROM public.bookings AS b WHERE b.id = rental.booking_id;
    PERFORM rental_ops.require_employee(p_employee, branch_id);

    SELECT * INTO existing_payment FROM public.payments WHERE operation_key = p_key;
    IF FOUND THEN
        IF ROW(existing_payment.rental_id, existing_payment.employee_id, existing_payment.kind,
               existing_payment.amount, existing_payment.original_payment_id)
           IS DISTINCT FROM ROW(p_rental, p_employee, p_kind, p_amount, p_original) THEN
            RAISE EXCEPTION USING ERRCODE = '23505', CONSTRAINT = 'uq_payments_operation_key',
                MESSAGE = 'payment_key_conflict';
        END IF;
        RETURN existing_payment.id;
    END IF;
    IF rental.closed_at IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'rental_already_closed';
    END IF;
    IF p_key IS NULL OR p_amount IS NULL OR p_amount NOT BETWEEN 0.01 AND 9999999999.99
       OR p_amount <> round(p_amount, 2) OR p_kind IS NULL
       OR p_kind NOT IN ('rental_payment', 'rental_refund', 'deposit_refund')
       OR (p_kind = 'rental_payment') <> (p_original IS NULL) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_payment_input';
    END IF;
    IF p_original IS NOT NULL THEN
        SELECT * INTO original_payment FROM public.payments WHERE id = p_original AND rental_id = rental.id;
        IF NOT FOUND OR original_payment.kind <> (CASE p_kind
            WHEN 'rental_refund' THEN 'rental_payment' ELSE 'deposit_received' END)
           OR (p_kind = 'deposit_refund' AND rental.returned_at IS NULL) THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'invalid_original_payment';
        END IF;
        SELECT coalesce(sum(amount), 0) INTO refunded
        FROM public.payments WHERE original_payment_id = p_original AND rental_id = rental.id;
        IF refunded + p_amount > original_payment.amount THEN
            RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'refund_exceeds_original_payment';
        END IF;
    END IF;

    PERFORM rental_ops.audit_actor('employee', p_employee);
    INSERT INTO public.payments (rental_id, employee_id, kind, amount, operation_key, original_payment_id)
    VALUES (rental.id, p_employee, p_kind, p_amount, p_key, p_original)
    RETURNING id INTO payment_id;
    RETURN payment_id;
END;
$$;

CREATE FUNCTION rental_ops.rental_balance(p_rental bigint)
RETURNS TABLE (charges numeric, rental_paid numeric, rental_due numeric, deposit_due numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT charge.total, payment.rent, charge.total - payment.rent, payment.deposit
    FROM public.rentals AS r
    CROSS JOIN LATERAL (
        SELECT coalesce(sum(CASE WHEN kind = 'discount' THEN -amount ELSE amount END), 0) AS total
        FROM public.rental_charges WHERE rental_id = r.id
    ) AS charge
    CROSS JOIN LATERAL (
        SELECT
            coalesce(sum(CASE kind WHEN 'rental_payment' THEN amount WHEN 'rental_refund' THEN -amount END), 0) AS rent,
            coalesce(sum(CASE kind WHEN 'deposit_received' THEN amount WHEN 'deposit_refund' THEN -amount END), 0) AS deposit
        FROM public.payments WHERE rental_id = r.id
    ) AS payment
    WHERE r.id = p_rental;
$$;

CREATE FUNCTION rental_ops.close_rental(p_rental bigint, p_employee bigint, p_closed_at timestamptz)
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
    IF rental.returned_at IS NULL OR p_closed_at IS NULL OR NOT isfinite(p_closed_at)
       OR p_closed_at < rental.returned_at
       OR NOT EXISTS (SELECT FROM public.inspections WHERE rental_id = rental.id AND kind = 'return')
       OR NOT EXISTS (SELECT FROM public.rental_charges WHERE rental_id = rental.id AND kind = 'base') THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'rental_return_incomplete';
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

CREATE FUNCTION rental_ops.plan_maintenance(
    p_car bigint, p_employee bigint, p_kind text, p_start timestamptz, p_end timestamptz,
    p_notes text DEFAULT NULL
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    car public.cars;
    maintenance_id bigint;
BEGIN
    SELECT * INTO car FROM public.cars WHERE id = p_car FOR UPDATE;
    IF NOT FOUND OR car.status <> 'active' THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_unavailable';
    END IF;
    PERFORM rental_ops.require_employee(p_employee, car.branch_id);
    INSERT INTO public.maintenance (car_id, kind, status, starts_at, ends_at, note)
    VALUES (car.id, p_kind, 'planned', p_start, p_end, p_notes)
    RETURNING id INTO maintenance_id;
    RETURN maintenance_id;
END;
$$;

CREATE FUNCTION rental_ops.change_maintenance(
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
    CASE p_action
        WHEN 'start' THEN
            IF service_job.status <> 'planned' OR car.status <> 'active' OR p_at IS NULL
               OR NOT isfinite(p_at) OR p_at < service_job.starts_at THEN
                RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_cannot_start';
            END IF;
            UPDATE public.maintenance SET status = 'in_progress', started_at = p_at WHERE id = service_job.id;
        WHEN 'complete' THEN
            IF service_job.status <> 'in_progress' OR p_at IS NULL OR NOT isfinite(p_at)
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

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA rental_ops FROM PUBLIC;
REVOKE ALL ON TABLE public.audit_log FROM PUBLIC;
