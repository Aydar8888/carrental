SET LOCAL ROLE rental_app;
DO $$
BEGIN
    IF has_table_privilege(current_user, 'audit_log', 'SELECT')
       OR has_table_privilege(current_user, 'payments', 'INSERT')
       OR has_table_privilege(current_user, 'bookings', 'UPDATE')
       OR NOT has_function_privilege(current_user, 'issue_car(integer,integer,integer,text)', 'EXECUTE')
    THEN
        RAISE EXCEPTION 'Неверные права приложения';
    END IF;
END;
$$;
