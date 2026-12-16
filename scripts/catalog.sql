INSERT INTO branches (name, address, phone)
VALUES
    ('Центр', 'Москва, Тверская, 10', '+74950000001'),
    ('Юг', 'Москва, Варшавское шоссе, 15', '+74950000002');

INSERT INTO employees (branch_id, full_name, phone, position)
VALUES
    (1, 'Иван Смирнов', '+79990000001', 'Менеджер'),
    (2, 'Ольга Соколова', '+79990000002', 'Менеджер');

INSERT INTO car_categories (name, daily_price)
VALUES
    ('Эконом', 2000),
    ('Комфорт', 3200);

INSERT INTO services (name, price)
VALUES
    ('Детское кресло', 500),
    ('Навигатор', 300);

INSERT INTO customers (full_name, phone, email)
SELECT (ARRAY['Анна', 'Мария', 'Дарья', 'Алёна', 'Ирина'])[1 + i % 5] || ' ' ||
       (ARRAY['Петрова', 'Иванова', 'Орлова', 'Козлова', 'Морозова', 'Белова', 'Волкова'])[1 + i % 7],
       '+7900' || LPAD(i::TEXT, 7, '0'), 'user' || i || '@example.org'
FROM generate_series(1, 150) i
ORDER BY i;

INSERT INTO driver_licenses (customer_id, license_number, issue_date, expiry_date)
SELECT id, '77' || LPAD(id::TEXT, 8, '0'), CURRENT_DATE - 2000,
       CURRENT_DATE + CASE WHEN id = 150 THEN -1 ELSE 1500 END
FROM customers;

INSERT INTO cars (branch_id, category_id, brand, model, plate_number, production_year, mileage)
SELECT 1 + i % 2, 1 + i % 2, CASE WHEN i % 2 = 0 THEN 'Kia' ELSE 'Toyota' END,
       CASE WHEN i % 2 = 0 THEN 'Rio' ELSE 'Camry' END, 'А' || (100 + i) || 'ВС77', 2019 + i % 5, 10000
FROM generate_series(1, 40) i
ORDER BY i;
