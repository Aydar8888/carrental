DO $$
BEGIN
    IF (SELECT COUNT(*) FROM report_month) <> 1 OR
       (SELECT revenue FROM report_month) IS DISTINCT FROM 6800 THEN
        RAISE EXCEPTION 'Ошибка доходов';
    END IF;
    IF (SELECT net_cash FROM report_fleet) IS DISTINCT FROM 6000 THEN
        RAISE EXCEPTION 'Ошибка расчёта расходов';
    END IF;
    IF (SELECT cancelled_pct FROM report_channels) IS DISTINCT FROM 0 OR
       (SELECT total FROM report_channels) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'Ошибка каналов';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM audit_log WHERE entity = 'bookings' AND operation = 'UPDATE'
                   AND old_data ->> 'status' = 'confirmed' AND new_data ->> 'status' = 'fulfilled')
       OR NOT EXISTS (SELECT 1 FROM audit_log WHERE entity = 'rentals' AND operation = 'INSERT') THEN
        RAISE EXCEPTION 'Ошибка аудита';
    END IF;
END;
$$;
