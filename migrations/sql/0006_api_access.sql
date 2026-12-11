ALTER TABLE public.customers ADD COLUMN is_active boolean NOT NULL DEFAULT true;

CREATE SCHEMA api_security;
REVOKE ALL ON SCHEMA api_security FROM PUBLIC;

CREATE TABLE api_security.accounts (
    username text PRIMARY KEY CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
    password_hash text NOT NULL CHECK (left(password_hash, 10) = '$argon2id$'),
    customer_id bigint UNIQUE REFERENCES public.customers (id) ON DELETE RESTRICT,
    employee_id bigint UNIQUE REFERENCES public.employees (id) ON DELETE RESTRICT,
    token_version bigint NOT NULL DEFAULT 1 CHECK (token_version > 0),
    CHECK ((customer_id IS NULL) <> (employee_id IS NULL))
);

CREATE FUNCTION api_security.get_account(p_username text)
RETURNS TABLE (
    username text, password_hash text, token_version bigint, customer_id bigint,
    employee_id bigint, role text, branch_id bigint
) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT a.username, a.password_hash, a.token_version, a.customer_id, a.employee_id,
           CASE WHEN a.customer_id IS NOT NULL THEN 'customer' ELSE e.role END, e.branch_id
    FROM api_security.accounts AS a
    LEFT JOIN public.customers AS c ON c.id = a.customer_id
    LEFT JOIN public.employees AS e ON e.id = a.employee_id
    WHERE a.username = p_username AND (c.is_active IS TRUE OR e.is_active IS TRUE);
$$;

CREATE FUNCTION api_security.register_customer(p_username text, p_hash text, p_name text, p_email text, p_phone text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    new_customer bigint;
BEGIN
    INSERT INTO public.customers (full_name, email, phone)
    VALUES (p_name, p_email, p_phone) RETURNING id INTO new_customer;
    INSERT INTO api_security.accounts (username, password_hash, customer_id)
    VALUES (p_username, p_hash, new_customer);
    RETURN new_customer;
END;
$$;

CREATE FUNCTION api_security.require_admin(p_employee bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM id FROM public.employees WHERE id = p_employee AND role = 'admin' AND is_active FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'employee_not_authorized';
    END IF;
END;
$$;

CREATE FUNCTION api_security.update_customer(
    p_id bigint, p_actor_customer bigint, p_actor_employee bigint, p_name text,
    p_email text, p_phone text, p_set_phone boolean, p_active boolean
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF p_actor_employee IS NOT NULL THEN
        PERFORM api_security.require_admin(p_actor_employee);
    ELSIF p_id IS DISTINCT FROM p_actor_customer OR p_active IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'customer_not_authorized';
    END IF;
    UPDATE public.customers SET full_name = coalesce(p_name, full_name), email = coalesce(p_email, email),
        phone = CASE WHEN p_set_phone THEN p_phone ELSE phone END,
        is_active = coalesce(p_active, is_active)
    WHERE id = p_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'customer_not_found';
    END IF;
    RETURN p_id;
END;
$$;

CREATE FUNCTION api_security.add_license(
    p_customer bigint, p_country text, p_number text, p_issued date, p_expires date
) RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    INSERT INTO public.driver_licenses (customer_id, issuing_country, license_number, issued_on, expires_on)
    VALUES (p_customer, p_country, p_number, p_issued, p_expires)
    RETURNING id;
$$;

CREATE FUNCTION api_security.customer_licenses(p_customer bigint)
RETURNS TABLE (id bigint, issuing_country text, license_number text, issued_on date, expires_on date, revoked_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    SELECT d.id, d.issuing_country, d.license_number, d.issued_on, d.expires_on, d.revoked_at
    FROM public.driver_licenses AS d WHERE d.customer_id = p_customer ORDER BY d.expires_on DESC, d.id;
$$;

CREATE FUNCTION api_security.save_car(
    p_admin bigint, p_id bigint, p_branch bigint, p_category bigint, p_vin text, p_plate text,
    p_make text, p_model text, p_mileage integer, p_commissioned date, p_status text
) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET carrental.actor_kind = 'system' SET carrental.actor_id = '' AS $$
DECLARE
    saved bigint;
BEGIN
    PERFORM api_security.require_admin(p_admin);
    PERFORM rental_ops.audit_actor('employee', p_admin);
    IF p_id IS NULL THEN
        INSERT INTO public.cars (
            branch_id, category_id, vin, plate_number, make, model,
            mileage_km, commissioned_on, commissioned_mileage_km
        ) VALUES (p_branch, p_category, p_vin, p_plate, p_make, p_model, p_mileage, p_commissioned, p_mileage)
        RETURNING id INTO saved;
    ELSE
        UPDATE public.cars SET branch_id = coalesce(p_branch, branch_id),
            category_id = coalesce(p_category, category_id), plate_number = coalesce(p_plate, plate_number),
            make = coalesce(p_make, make), model = coalesce(p_model, model), status = coalesce(p_status, status)
        WHERE id = p_id RETURNING id INTO saved;
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE = 'P0002', MESSAGE = 'car_not_found';
        END IF;
    END IF;
    RETURN saved;
END;
$$;

REVOKE ALL ON ALL FUNCTIONS IN SCHEMA api_security FROM PUBLIC;
REVOKE ALL ON TABLE api_security.accounts FROM PUBLIC;
