SET LOCAL TIME ZONE 'Europe/Moscow';
DO $$
DECLARE
    car INTEGER;
    branch INTEGER;
    day DATE;
    price INTEGER;
    b INTEGER;
    r INTEGER;
    km INTEGER;
BEGIN
    FOR i IN 1..600 LOOP
        car := 1 + (i - 1) % 40;
        branch := 1 + car % 2;
        day := CURRENT_DATE - 300 + ((i - 1) / 40) * 20 + i % 7;
        price := CASE WHEN branch = 1 THEN 2000 ELSE 3200 END;
        IF i <= 300 THEN
            price := price - 200;
        END IF;
        INSERT INTO bookings (
            customer_id, car_id, start_date, end_date, agreed_daily_price, created_at, channel
        )
        VALUES (1 + (i - 1) % 149, car, day, day + 2, price, day - 5,
                CASE WHEN i % 3 = 0 THEN 'phone' ELSE 'office' END)
        RETURNING id INTO b;
        IF i % 9 = 0 THEN
            PERFORM cancel_booking(b);
            CONTINUE;
        END IF;
        IF i % 4 = 0 THEN
            INSERT INTO booking_services
            VALUES (b, 1, 450);
        END IF;
        SELECT mileage INTO km FROM cars
        WHERE id = car;
        INSERT INTO rentals (booking_id, issued_at, returned_at)
        VALUES (b, day + TIME '10:00', day + 2 + TIME '09:00')
        RETURNING id INTO r;
        UPDATE bookings
        SET status = 'fulfilled'
        WHERE id = b;
        INSERT INTO inspections (rental_id, employee_id, inspection_type, inspected_at, mileage)
        VALUES (r, branch, 'pickup', day + TIME '10:00', km);
        INSERT INTO inspections (rental_id, employee_id, inspection_type, inspected_at, mileage)
        VALUES (r, branch, 'return', day + 2 + TIME '09:00', km + 100 + i % 250);
        IF i % 31 <> 0 THEN
            INSERT INTO payments (rental_id, amount, payment_method, paid_at)
            VALUES (
                r, rental_total(r),
                CASE WHEN i % 5 = 0 THEN 'cash' ELSE 'card' END,
                day + 2 + TIME '09:10'
            );
        END IF;
    END LOOP;
END;
$$;
INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
SELECT id, CURRENT_DATE - 8, CURRENT_DATE - 7, 'Замена масла', 3500 FROM cars
WHERE id % 3 = 0;
INSERT INTO maintenance (car_id, start_date, end_date, description, cost)
VALUES (40, CURRENT_DATE, CURRENT_DATE + 2, 'Диагностика', 1200);
SELECT book_car(i, i, CURRENT_DATE, CURRENT_DATE + 2) FROM generate_series(1, 5) i;
SELECT issue_car(booking.id, 2, car.mileage)
FROM bookings AS booking
JOIN cars AS car ON car.id = booking.car_id
WHERE booking.car_id = 1 AND booking.status = 'confirmed';

SELECT book_car(i, i, CURRENT_DATE + 4, CURRENT_DATE + 7) FROM generate_series(1, 20) i;
REFRESH MATERIALIZED VIEW monthly_revenue;
