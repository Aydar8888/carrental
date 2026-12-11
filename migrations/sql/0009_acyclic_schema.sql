-- Ссылочные идентификаторы остаются в данных и API. Для шести связей
-- проверку существования и защиту ключа выполняют триггеры.
CREATE FUNCTION rental_ops.check_original_payment()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF NEW.original_payment_id IS NULL THEN
        RETURN NULL;
    END IF;

    -- Возврат должен ссылаться на операцию в том же договоре.
    PERFORM id FROM public.payments
    WHERE id = NEW.original_payment_id AND rental_id = NEW.rental_id
    FOR KEY SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23503', CONSTRAINT = 'fk_payments_original',
            MESSAGE = 'reference_not_found';
    END IF;
    RETURN NULL;
END;
$$;

CREATE FUNCTION rental_ops.protect_reference()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    referenced boolean;
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        EXECUTE format('SELECT EXISTS (SELECT FROM public.%I)', TG_ARGV[0]) INTO referenced;
        IF referenced THEN
            RAISE EXCEPTION USING ERRCODE = '23503', CONSTRAINT = TG_ARGV[2],
                MESSAGE = 'reference_in_use';
        END IF;
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.id = OLD.id THEN
            IF TG_TABLE_NAME <> 'payments' THEN
                RETURN NULL;
            END IF;
            IF NEW.rental_id = OLD.rental_id THEN
                RETURN NULL;
            END IF;
        END IF;
    END IF;

    -- Для проверки после ожидания блокировки нужен свежий снимок.
    -- Прикладные транзакции используют READ COMMITTED.
    IF current_setting('transaction_isolation') NOT IN ('read committed', 'read uncommitted') THEN
        RAISE EXCEPTION USING ERRCODE = '0A000', MESSAGE = 'reference_change_requires_read_committed';
    END IF;

    IF TG_TABLE_NAME = 'payments' THEN
        SELECT EXISTS (
            SELECT FROM public.payments
            WHERE original_payment_id = OLD.id AND rental_id = OLD.rental_id
        ) INTO referenced;
    ELSE
        EXECUTE format('SELECT EXISTS (SELECT FROM public.%I WHERE %I = $1)', TG_ARGV[0], TG_ARGV[1])
            INTO referenced USING OLD.id;
    END IF;

    IF referenced THEN
        RAISE EXCEPTION USING ERRCODE = '23503', CONSTRAINT = TG_ARGV[2],
            MESSAGE = 'reference_in_use';
    END IF;
    RETURN NULL;
END;
$$;

REVOKE ALL ON FUNCTION rental_ops.check_original_payment() FROM PUBLIC;
REVOKE ALL ON FUNCTION rental_ops.protect_reference() FROM PUBLIC;

-- Обычные FK проверяют записи до замены. Обе стороны переводятся
-- на триггеры в одной транзакции миграции.
ALTER TABLE public.bookings DROP CONSTRAINT fk_bookings_branch;
ALTER TABLE public.tariffs DROP CONSTRAINT fk_tariffs_category;
ALTER TABLE public.rentals DROP CONSTRAINT fk_rentals_driver_license;
ALTER TABLE public.inspections DROP CONSTRAINT fk_inspections_employee;
ALTER TABLE public.payments DROP CONSTRAINT fk_payments_employee, DROP CONSTRAINT fk_payments_original;

CREATE TRIGGER payments_original_reference AFTER INSERT OR UPDATE OF rental_id, original_payment_id ON public.payments
FOR EACH ROW EXECUTE FUNCTION rental_ops.check_original_payment();

CREATE TRIGGER branches_booking_reference AFTER DELETE OR UPDATE OF id ON public.branches
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('bookings', 'branch_id', 'fk_bookings_branch');
CREATE TRIGGER categories_tariff_reference AFTER DELETE OR UPDATE OF id ON public.car_categories
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('tariffs', 'category_id', 'fk_tariffs_category');
CREATE TRIGGER licenses_rental_reference AFTER DELETE OR UPDATE OF id ON public.driver_licenses
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('rentals', 'driver_license_id', 'fk_rentals_driver_license');
CREATE TRIGGER employees_inspection_reference AFTER DELETE OR UPDATE OF id ON public.employees
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('inspections', 'employee_id', 'fk_inspections_employee');
CREATE TRIGGER employees_payment_reference AFTER DELETE OR UPDATE OF id ON public.employees
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('payments', 'employee_id', 'fk_payments_employee');
CREATE TRIGGER payments_refund_reference AFTER DELETE OR UPDATE OF id, rental_id ON public.payments
FOR EACH ROW EXECUTE FUNCTION rental_ops.protect_reference('payments', 'original_payment_id', 'fk_payments_original');

-- После TRUNCATE всего набора дочерние таблицы уже пусты.
-- Очистка только справочника с зависимыми записями запрещена.
CREATE TRIGGER branches_booking_truncate AFTER TRUNCATE ON public.branches
FOR EACH STATEMENT EXECUTE FUNCTION rental_ops.protect_reference('bookings', 'branch_id', 'fk_bookings_branch');
CREATE TRIGGER categories_tariff_truncate AFTER TRUNCATE ON public.car_categories
FOR EACH STATEMENT EXECUTE FUNCTION rental_ops.protect_reference('tariffs', 'category_id', 'fk_tariffs_category');
CREATE TRIGGER licenses_rental_truncate AFTER TRUNCATE ON public.driver_licenses
FOR EACH STATEMENT EXECUTE FUNCTION rental_ops.protect_reference('rentals', 'driver_license_id', 'fk_rentals_driver_license');
CREATE TRIGGER employees_inspection_truncate AFTER TRUNCATE ON public.employees
FOR EACH STATEMENT EXECUTE FUNCTION rental_ops.protect_reference('inspections', 'employee_id', 'fk_inspections_employee');
CREATE TRIGGER employees_payment_truncate AFTER TRUNCATE ON public.employees
FOR EACH STATEMENT EXECUTE FUNCTION rental_ops.protect_reference('payments', 'employee_id', 'fk_payments_employee');

ALTER TABLE public.tariffs ADD COLUMN category_code_snapshot text;
ALTER TABLE public.bookings ADD COLUMN branch_code_snapshot text, ADD COLUMN branch_name_snapshot text;
ALTER TABLE public.rentals ADD COLUMN license_country_snapshot text, ADD COLUMN license_expiry_snapshot date;
ALTER TABLE public.inspections ADD COLUMN employee_name_snapshot text;
ALTER TABLE public.payments ADD COLUMN employee_name_snapshot text;

-- Дополнительные поля не входят в отслеживаемые снимки аудита.
UPDATE public.tariffs AS t SET category_code_snapshot = c.code
FROM public.car_categories AS c WHERE c.id = t.category_id;
UPDATE public.bookings AS b SET branch_code_snapshot = br.code, branch_name_snapshot = br.name
FROM public.branches AS br WHERE br.id = b.branch_id;
UPDATE public.rentals AS r SET license_country_snapshot = l.issuing_country, license_expiry_snapshot = l.expires_on
FROM public.driver_licenses AS l WHERE l.id = r.driver_license_id;
UPDATE public.inspections AS i SET employee_name_snapshot = e.full_name
FROM public.employees AS e WHERE e.id = i.employee_id;
UPDATE public.payments AS p SET employee_name_snapshot = e.full_name
FROM public.employees AS e WHERE e.id = p.employee_id;

CREATE FUNCTION rental_ops.capture_reference_snapshot()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    CASE TG_TABLE_NAME
        WHEN 'bookings' THEN
            SELECT code, name INTO NEW.branch_code_snapshot, NEW.branch_name_snapshot
            FROM public.branches WHERE id = NEW.branch_id FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = '23503', CONSTRAINT = 'fk_bookings_branch',
                    MESSAGE = 'reference_not_found';
            END IF;
        WHEN 'tariffs' THEN
            SELECT code INTO NEW.category_code_snapshot
            FROM public.car_categories WHERE id = NEW.category_id FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = '23503', CONSTRAINT = 'fk_tariffs_category',
                    MESSAGE = 'reference_not_found';
            END IF;
        WHEN 'rentals' THEN
            SELECT issuing_country, expires_on INTO NEW.license_country_snapshot, NEW.license_expiry_snapshot
            FROM public.driver_licenses WHERE id = NEW.driver_license_id FOR KEY SHARE;
            -- Ошибку по удостоверению выдаёт действующий триггер проверки выдачи.
        ELSE
            SELECT full_name INTO NEW.employee_name_snapshot
            FROM public.employees WHERE id = NEW.employee_id FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION USING ERRCODE = '23503',
                    CONSTRAINT = TG_ARGV[0], MESSAGE = 'reference_not_found';
            END IF;
    END CASE;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION rental_ops.capture_reference_snapshot() FROM PUBLIC;

CREATE TRIGGER bookings_reference_snapshot BEFORE INSERT OR UPDATE OF branch_id ON public.bookings
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_reference_snapshot();
CREATE TRIGGER tariffs_reference_snapshot BEFORE INSERT OR UPDATE OF category_id ON public.tariffs
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_reference_snapshot();
CREATE TRIGGER rentals_reference_snapshot BEFORE INSERT OR UPDATE OF driver_license_id ON public.rentals
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_reference_snapshot();
CREATE TRIGGER inspections_reference_snapshot BEFORE INSERT OR UPDATE OF employee_id ON public.inspections
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_reference_snapshot('fk_inspections_employee');
CREATE TRIGGER payments_reference_snapshot BEFORE INSERT OR UPDATE OF employee_id ON public.payments
FOR EACH ROW EXECUTE FUNCTION rental_ops.capture_reference_snapshot('fk_payments_employee');

ALTER TABLE public.tariffs ALTER COLUMN category_code_snapshot SET NOT NULL;
ALTER TABLE public.bookings ALTER COLUMN branch_code_snapshot SET NOT NULL, ALTER COLUMN branch_name_snapshot SET NOT NULL;
ALTER TABLE public.rentals ALTER COLUMN license_country_snapshot SET NOT NULL, ALTER COLUMN license_expiry_snapshot SET NOT NULL;
ALTER TABLE public.inspections ALTER COLUMN employee_name_snapshot SET NOT NULL;
ALTER TABLE public.payments ALTER COLUMN employee_name_snapshot SET NOT NULL;
