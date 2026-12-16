CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username VARCHAR(64) UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'manager', 'mechanic', 'analyst')),
    employee_id INTEGER UNIQUE REFERENCES employees (id),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    version INTEGER NOT NULL DEFAULT 1,
    CHECK (role = 'admin' OR employee_id IS NOT NULL)
);
GRANT SELECT, INSERT, UPDATE(active, version) ON accounts TO rental_app;
GRANT INSERT ON employees TO rental_app;

CREATE TABLE IF NOT EXISTS account_actions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id INTEGER NOT NULL REFERENCES accounts (id),
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    entity TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    operation TEXT NOT NULL
);
GRANT SELECT ON account_actions TO rental_app;

CREATE OR REPLACE FUNCTION account_action() RETURNS TRIGGER
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    actor INTEGER := NULLIF(current_setting('rental.actor', TRUE), '')::INTEGER;
    who RECORD;
    target_branch INTEGER;
    vehicle INTEGER;
    row_data RECORD;
BEGIN
    IF actor IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT a.role, a.employee_id, e.branch_id INTO STRICT who
    FROM accounts a
    LEFT JOIN employees e ON e.id = a.employee_id
    WHERE a.id = actor AND a.active;

    IF TG_OP = 'DELETE' THEN
        row_data := OLD;
    ELSE
        row_data := NEW;
    END IF;

    IF who.role <> 'admin' THEN
        IF TG_TABLE_NAME = 'cars' THEN
            target_branch := row_data.branch_id;
        ELSIF TG_TABLE_NAME IN ('bookings', 'maintenance') THEN
            vehicle := row_data.car_id;
            IF TG_TABLE_NAME = 'maintenance' AND TG_OP = 'UPDATE' THEN
                IF NOT EXISTS (SELECT 1 FROM cars WHERE id = OLD.car_id AND branch_id = who.branch_id)
                THEN
                    RAISE EXCEPTION 'Другой филиал' USING ERRCODE = '42501';
                END IF;
            END IF;
        ELSIF TG_TABLE_NAME = 'rentals' THEN
            SELECT car_id INTO vehicle FROM bookings
            WHERE id = row_data.booking_id;
        ELSIF TG_TABLE_NAME = 'payments' THEN
            SELECT b.car_id INTO vehicle FROM bookings b
            JOIN rentals r ON b.id = r.booking_id
            WHERE r.id = row_data.rental_id;
        ELSIF TG_TABLE_NAME = 'inspections' THEN
            IF row_data.employee_id <> who.employee_id THEN
                RAISE EXCEPTION 'Нельзя подписать чужой осмотр' USING ERRCODE = '42501';
            END IF;
        END IF;
        IF vehicle IS NOT NULL THEN
            SELECT branch_id INTO STRICT target_branch FROM cars
            WHERE id = vehicle;
        END IF;
        IF target_branch IS NOT NULL AND target_branch <> who.branch_id THEN
            RAISE EXCEPTION 'Другой филиал' USING ERRCODE = '42501';
        END IF;
    END IF;

    INSERT INTO account_actions (actor_id, entity, entity_id, operation)
    VALUES (actor, TG_TABLE_NAME, row_data.id, TG_OP);
    RETURN NULL;
END;
$$;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY['accounts', 'employees', 'customers', 'driver_licenses', 'bookings',
        'rentals', 'inspections', 'payments', 'maintenance', 'cars', 'services']
    LOOP
        EXECUTE format('CREATE OR REPLACE TRIGGER track_actor AFTER INSERT OR UPDATE OR DELETE
                        ON %I FOR EACH ROW EXECUTE FUNCTION account_action()', t);
    END LOOP;
END;
$$;
