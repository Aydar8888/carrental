DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rental_app') THEN
        CREATE ROLE rental_app LOGIN;
    END IF;
END;
$$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO rental_app;
GRANT SELECT ON branches, cars, car_categories, customers, employees, driver_licenses,
    services, maintenance, bookings, booking_services, rentals, inspections, payments,
    booking_details, unpaid_rentals, monthly_revenue TO rental_app;
GRANT INSERT, UPDATE, DELETE ON customers, driver_licenses, services TO rental_app;
GRANT INSERT, DELETE ON cars TO rental_app;
GRANT UPDATE(brand, model, plate_number, production_year) ON cars TO rental_app;
GRANT INSERT, UPDATE, DELETE ON maintenance TO rental_app;
REVOKE EXECUTE ON FUNCTION book_car(INTEGER, INTEGER, DATE, DATE, INTEGER[], TEXT),
    issue_car(INTEGER, INTEGER, INTEGER, TEXT), cancel_booking(INTEGER),
    return_car(INTEGER, INTEGER, INTEGER, NUMERIC, TEXT), pay_rental(INTEGER, NUMERIC, TEXT),
    rental_total(INTEGER) FROM PUBLIC;
DO $$
DECLARE
    fn REGPROCEDURE;
BEGIN
    FOREACH fn IN ARRAY ARRAY[
        'book_car(integer,integer,date,date,integer[],text)'::regprocedure,
        'cancel_booking(integer)'::regprocedure,
        'issue_car(integer,integer,integer,text)'::regprocedure,
        'return_car(integer,integer,integer,numeric,text)'::regprocedure,
        'pay_rental(integer,numeric,text)'::regprocedure
    ] LOOP
        EXECUTE format('ALTER FUNCTION %s SECURITY DEFINER', fn);
        EXECUTE format('ALTER FUNCTION %s SET search_path = pg_catalog, public, pg_temp', fn);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO rental_app', fn);
    END LOOP;
END;
$$;

GRANT EXECUTE ON FUNCTION rental_total(INTEGER) TO rental_app;
ALTER ROLE rental_app SET timezone = 'Europe/Moscow';
