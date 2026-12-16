CREATE TEMP TABLE incoming (
    row_no INTEGER GENERATED ALWAYS AS IDENTITY,
    full_name TEXT,
    phone TEXT,
    email TEXT
);

INSERT INTO incoming (full_name, phone, email)
VALUES
    ('Импорт', '+79012345678', 'test@example.org'),
    ('Ошибка', '123', NULL),
    ('Дубликат', '+79012345678', NULL);
