CREATE SCHEMA rental_ops;
REVOKE ALL ON SCHEMA rental_ops FROM PUBLIC;

CREATE FUNCTION rental_ops.require_employee(p_employee bigint, p_branch bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM id FROM public.employees
    WHERE id = p_employee AND is_active AND (branch_id = p_branch OR role = 'admin')
    FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'employee_not_authorized';
    END IF;
END;
$$;

CREATE FUNCTION rental_ops.audit_actor(p_kind text, p_id bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM set_config('carrental.actor_kind', p_kind, true);
    PERFORM set_config('carrental.actor_id', coalesce(p_id::text, ''), true);
END;
$$;

CREATE FUNCTION rental_ops.capture_audit()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    fields text[];
    previous jsonb;
    current_value jsonb;
    actor_id bigint := nullif(current_setting('carrental.actor_id', true), '')::bigint;
BEGIN
    fields := CASE TG_TABLE_NAME
        WHEN 'cars' THEN ARRAY['id', 'branch_id', 'category_id', 'make', 'model', 'mileage_km',
                              'commissioned_on', 'commissioned_mileage_km', 'status']
        WHEN 'bookings' THEN ARRAY['id', 'car_id', 'branch_id', 'tariff_id', 'starts_at',
                                  'ends_at', 'status', 'daily_rate', 'discount_pct',
                                  'deposit_amount', 'late_daily_rate']
        WHEN 'rentals' THEN ARRAY['id', 'booking_id', 'car_id', 'issued_at', 'returned_at', 'closed_at']
        WHEN 'payments' THEN ARRAY['id', 'rental_id', 'kind', 'amount', 'posted_at', 'original_payment_id']
    END;
    IF TG_OP <> 'INSERT' THEN
        SELECT jsonb_object_agg(key, value) INTO previous
        FROM jsonb_each(to_jsonb(OLD)) WHERE key = ANY(fields);
    END IF;
    IF TG_OP <> 'DELETE' THEN
        SELECT jsonb_object_agg(key, value) INTO current_value
        FROM jsonb_each(to_jsonb(NEW)) WHERE key = ANY(fields);
    END IF;
    IF previous IS DISTINCT FROM current_value THEN
        INSERT INTO public.audit_log (table_name, record_id, operation, actor_kind, actor_id, old_data, new_data)
        VALUES (
            TG_TABLE_NAME, coalesce((current_value->>'id')::bigint, (previous->>'id')::bigint), TG_OP,
            CASE WHEN actor_id IS NULL THEN 'system' ELSE current_setting('carrental.actor_kind') END,
            actor_id, previous, current_value
        );
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION rental_ops.guard_mileage()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.mileage_km < OLD.mileage_km THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'mileage_cannot_decrease';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION rental_ops.guard_branch_time_zone()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_timezone_names WHERE name = NEW.time_zone) THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'invalid_branch_time_zone';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION rental_ops.guard_car_reassignment()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF (NEW.branch_id IS DISTINCT FROM OLD.branch_id
        OR NEW.category_id IS DISTINCT FROM OLD.category_id
        OR (NEW.status = 'retired' AND NEW.status IS DISTINCT FROM OLD.status))
       AND (
           EXISTS (
               SELECT FROM public.bookings
               WHERE car_id = OLD.id AND status = 'confirmed' AND ends_at > statement_timestamp()
           ) OR EXISTS (
               SELECT FROM public.rentals WHERE car_id = OLD.id AND returned_at IS NULL
           ) OR EXISTS (
               SELECT FROM public.maintenance WHERE car_id = OLD.id AND status IN ('planned', 'in_progress')
           )
       ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_has_active_commitments';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION rental_ops.guard_license()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    local_issue_date date;
    booking_customer bigint;
    license public.driver_licenses;
BEGIN
    SELECT (NEW.issued_at AT TIME ZONE br.time_zone)::date, b.customer_id
    INTO local_issue_date, booking_customer
    FROM public.bookings AS b JOIN public.branches AS br ON br.id = b.branch_id
    WHERE b.id = NEW.booking_id;

    SELECT * INTO license FROM public.driver_licenses
    WHERE id = NEW.driver_license_id FOR SHARE;
    IF NOT FOUND OR booking_customer IS NULL OR license.customer_id <> booking_customer
       OR local_issue_date NOT BETWEEN license.issued_on AND license.expires_on
       OR license.revoked_at <= NEW.issued_at THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'invalid_driver_license';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION rental_ops.guard_booking_maintenance()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.status NOT IN ('confirmed', 'fulfilled') THEN
        RETURN NEW;
    END IF;
    IF NEW.starts_at >= NEW.ends_at THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'ck_bookings_period',
            MESSAGE = 'invalid_booking_period';
    END IF;
    PERFORM id FROM public.cars WHERE id = NEW.car_id FOR UPDATE;
    IF EXISTS (
        SELECT FROM public.maintenance AS m
        WHERE m.car_id = NEW.car_id AND m.status IN ('planned', 'in_progress')
          AND tstzrange(m.starts_at, m.ends_at, '[)') && tstzrange(NEW.starts_at, NEW.ends_at, '[)')
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'booking_conflicts_with_maintenance';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION rental_ops.guard_maintenance_schedule()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.status NOT IN ('planned', 'in_progress') THEN
        RETURN NEW;
    END IF;
    IF NEW.starts_at >= NEW.ends_at THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'ck_maintenance_period',
            MESSAGE = 'invalid_maintenance_period';
    END IF;
    PERFORM id FROM public.cars WHERE id = NEW.car_id FOR UPDATE;
    IF EXISTS (
        SELECT FROM public.bookings AS b
        WHERE b.car_id = NEW.car_id AND b.status IN ('confirmed', 'fulfilled')
          AND tstzrange(b.starts_at, b.ends_at, '[)') && tstzrange(NEW.starts_at, NEW.ends_at, '[)')
    ) OR EXISTS (
        SELECT FROM public.maintenance AS m
        WHERE m.car_id = NEW.car_id AND m.id IS DISTINCT FROM NEW.id AND m.status IN ('planned', 'in_progress')
          AND tstzrange(m.starts_at, m.ends_at, '[)') && tstzrange(NEW.starts_at, NEW.ends_at, '[)')
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_schedule_conflict';
    END IF;
    IF NEW.status = 'in_progress' AND (
        EXISTS (
            SELECT FROM public.rentals WHERE car_id = NEW.car_id AND returned_at IS NULL
        ) OR EXISTS (
            SELECT FROM public.maintenance
            WHERE car_id = NEW.car_id AND id IS DISTINCT FROM NEW.id AND status = 'in_progress'
        )
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_unavailable_for_maintenance';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER cars_mileage_guard BEFORE UPDATE OF mileage_km ON public.cars
FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_mileage();
CREATE TRIGGER cars_reassignment_guard BEFORE UPDATE OF branch_id, category_id, status ON public.cars
FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_car_reassignment();
CREATE TRIGGER branches_time_zone_guard BEFORE INSERT OR UPDATE OF time_zone ON public.branches
FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_branch_time_zone();
CREATE TRIGGER rentals_license_guard BEFORE INSERT OR UPDATE OF booking_id, driver_license_id, issued_at
ON public.rentals FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_license();
CREATE TRIGGER bookings_maintenance_guard BEFORE INSERT OR UPDATE OF car_id, starts_at, ends_at, status
ON public.bookings FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_booking_maintenance();
CREATE TRIGGER maintenance_schedule_guard BEFORE INSERT OR UPDATE OF car_id, starts_at, ends_at, status
ON public.maintenance FOR EACH ROW EXECUTE FUNCTION rental_ops.guard_maintenance_schedule();

CREATE TRIGGER cars_audit AFTER INSERT OR UPDATE OR DELETE ON public.cars
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_audit();
CREATE TRIGGER bookings_audit AFTER INSERT OR UPDATE OR DELETE ON public.bookings
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_audit();
CREATE TRIGGER rentals_audit AFTER INSERT OR UPDATE OR DELETE ON public.rentals
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_audit();
CREATE TRIGGER payments_audit AFTER INSERT OR UPDATE OR DELETE ON public.payments
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_audit();
