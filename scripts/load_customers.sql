DO $$
DECLARE
    item RECORD;
    loaded INTEGER := 0;
BEGIN
    FOR item IN
        SELECT
            row_no,
            TRIM(full_name) AS name,
            TRIM(phone) AS tel,
            NULLIF(LOWER(TRIM(email)), '') AS mail
        FROM incoming
        ORDER BY row_no
    LOOP
        BEGIN
            IF item.name IS NULL OR length(item.name) NOT BETWEEN 1 AND 150 THEN
                RAISE EXCEPTION 'Проверьте имя';
            END IF;
            IF item.tel IS NULL OR item.tel !~ '^[+]?[0-9]{7,15}$' THEN
                RAISE EXCEPTION 'Проверьте телефон';
            END IF;
            IF item.mail IS NOT NULL AND item.mail !~ '^[^ @]+@[^ @]+[.][^ @]+$' THEN
                RAISE EXCEPTION 'Проверьте почту';
            END IF;
            INSERT INTO customers (full_name, phone, email)
            VALUES (item.name, item.tel, item.mail);
            loaded := loaded + 1;
        EXCEPTION
            WHEN unique_violation THEN RAISE WARNING 'Запись %: дубликат', item.row_no;
            WHEN raise_exception OR string_data_right_truncation THEN
                RAISE WARNING 'Запись %: %', item.row_no, SQLERRM;
        END;
    END LOOP;
    RAISE NOTICE 'Загружено % из %', loaded, (SELECT COUNT(*) FROM incoming);
END;
$$;
