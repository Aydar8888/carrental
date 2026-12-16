BEGIN READ ONLY;
DO $$
DECLARE
    n BIGINT;
BEGIN
    SELECT (SELECT COUNT(*) FROM bookings) + (SELECT COUNT(*) FROM rentals)
         + (SELECT COUNT(*) FROM inspections) + (SELECT COUNT(*) FROM payments)
         + (SELECT COUNT(*) FROM maintenance) + (SELECT COUNT(*) FROM booking_services) INTO n;
    IF n < 1000 THEN
        RAISE EXCEPTION 'Недостаточно операционных строк: %', n;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM bookings WHERE status = 'cancelled')
       OR NOT EXISTS (SELECT 1 FROM bookings WHERE status = 'confirmed')
       OR NOT EXISTS (SELECT 1 FROM rentals WHERE returned_at IS NULL)
       OR NOT EXISTS (SELECT 1 FROM unpaid_rentals)
       OR NOT EXISTS (SELECT 1 FROM driver_licenses WHERE expiry_date < CURRENT_DATE)
    THEN
        RAISE EXCEPTION 'Не представлены все состояния демонабора';
    END IF;
    IF (SELECT SUM(revenue) FROM monthly_revenue) IS DISTINCT FROM (SELECT SUM(amount) FROM payments)
    THEN
        RAISE EXCEPTION 'Сводка расходится с платежами. Проверьте make refresh';
    END IF;
    RAISE NOTICE 'Проверено операционных строк: %', n;
END;
$$;
ROLLBACK;
