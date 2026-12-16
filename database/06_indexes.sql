CREATE INDEX customer_bookings ON bookings (customer_id, start_date DESC, id DESC);

CREATE INDEX upcoming_pickups ON bookings (start_date, id) WHERE status = 'confirmed';

CREATE INDEX booking_history_by_car ON bookings (car_id, start_date DESC, id DESC);
