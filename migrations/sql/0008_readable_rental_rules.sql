CREATE OR REPLACE FUNCTION rental_ops.capture_audit()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    fields text[];
    previous jsonb;
    current_value jsonb;
    actor_id bigint := nullif(current_setting('carrental.actor_id', true), '')::bigint;
BEGIN
    -- В журнал попадают только явно перечисленные поля.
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
    IF previous IS NOT DISTINCT FROM current_value THEN
        RETURN NULL;
    END IF;

    INSERT INTO public.audit_log (table_name, record_id, operation, actor_kind, actor_id, old_data, new_data)
    VALUES (
        TG_TABLE_NAME, coalesce((current_value->>'id')::bigint, (previous->>'id')::bigint), TG_OP,
        CASE WHEN actor_id IS NULL THEN 'system' ELSE current_setting('carrental.actor_kind') END,
        actor_id, previous, current_value
    );
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.guard_car_reassignment()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    -- Проверяем обязательства при смене филиала, категории или выводе машины из парка.
    IF NOT coalesce(
        NEW.branch_id IS DISTINCT FROM OLD.branch_id
        OR NEW.category_id IS DISTINCT FROM OLD.category_id
        OR (NEW.status = 'retired' AND NEW.status IS DISTINCT FROM OLD.status),
        false
    ) THEN
        RETURN NEW;
    END IF;

    IF EXISTS (
        SELECT FROM public.bookings
        WHERE car_id = OLD.id AND status = 'confirmed' AND ends_at > statement_timestamp()
    ) OR EXISTS (
        SELECT FROM public.rentals WHERE car_id = OLD.id AND returned_at IS NULL
    ) OR EXISTS (
        SELECT FROM public.maintenance WHERE car_id = OLD.id AND status IN ('planned', 'in_progress')
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_has_active_commitments';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.guard_maintenance_schedule()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    service_period tstzrange;
BEGIN
    IF NEW.status NOT IN ('planned', 'in_progress') THEN
        RETURN NEW;
    END IF;
    IF NEW.starts_at >= NEW.ends_at THEN
        RAISE EXCEPTION USING ERRCODE = '23514', CONSTRAINT = 'ck_maintenance_period',
            MESSAGE = 'invalid_maintenance_period';
    END IF;
    -- Бронирование и обслуживание проверяют пересечения под блокировкой одной машины.
    PERFORM id FROM public.cars WHERE id = NEW.car_id FOR UPDATE;
    service_period := tstzrange(NEW.starts_at, NEW.ends_at, '[)');
    IF EXISTS (
        SELECT FROM public.bookings AS b
        WHERE b.car_id = NEW.car_id AND b.status IN ('confirmed', 'fulfilled')
          AND tstzrange(b.starts_at, b.ends_at, '[)') && service_period
    ) OR EXISTS (
        SELECT FROM public.maintenance AS m
        WHERE m.car_id = NEW.car_id AND m.id IS DISTINCT FROM NEW.id AND m.status IN ('planned', 'in_progress')
          AND tstzrange(m.starts_at, m.ends_at, '[)') && service_period
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'maintenance_schedule_conflict';
    END IF;
    -- Для запланированных работ достаточно проверить пересечения по расписанию.
    IF NEW.status IS DISTINCT FROM 'in_progress' THEN
        RETURN NEW;
    END IF;
    IF EXISTS (
        SELECT FROM public.rentals WHERE car_id = NEW.car_id AND returned_at IS NULL
    ) OR EXISTS (
        SELECT FROM public.maintenance
        WHERE car_id = NEW.car_id AND id IS DISTINCT FROM NEW.id AND status = 'in_progress'
    ) THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'car_unavailable_for_maintenance';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION rental_ops.rental_balance(p_rental bigint)
RETURNS TABLE (charges numeric, rental_paid numeric, rental_due numeric, deposit_due numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH charges AS (
        SELECT coalesce(sum(CASE WHEN kind = 'discount' THEN -amount ELSE amount END), 0) AS total
        FROM public.rental_charges
        WHERE rental_id = p_rental
    ),
    payments AS (
        SELECT
            coalesce(sum(CASE kind WHEN 'rental_payment' THEN amount WHEN 'rental_refund' THEN -amount END), 0) AS rent,
            coalesce(sum(CASE kind WHEN 'deposit_received' THEN amount WHEN 'deposit_refund' THEN -amount END), 0) AS deposit
        FROM public.payments
        WHERE rental_id = p_rental
    )
    SELECT charges.total, payments.rent, charges.total - payments.rent, payments.deposit
    FROM public.rentals AS rental
    CROSS JOIN charges
    CROSS JOIN payments
    WHERE rental.id = p_rental;
$$;

CREATE OR REPLACE FUNCTION rental_ops.register_payment(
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
    expected_kind text;
    refunded numeric;
    payment_id bigint;
BEGIN
    SELECT * INTO rental FROM public.rentals WHERE id = p_rental FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'rental_not_found';
    END IF;
    SELECT b.branch_id INTO branch_id FROM public.bookings AS b WHERE b.id = rental.booking_id;
    PERFORM rental_ops.require_employee(p_employee, branch_id);

    -- Повтор той же операции возвращает прежний платёж даже после закрытия договора.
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
        IF p_kind = 'rental_refund' THEN
            expected_kind := 'rental_payment';
        ELSE
            expected_kind := 'deposit_received';
        END IF;

        SELECT * INTO original_payment FROM public.payments WHERE id = p_original AND rental_id = rental.id;
        IF NOT FOUND OR original_payment.kind <> expected_kind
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
