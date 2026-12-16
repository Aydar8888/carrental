CREATE INDEX IF NOT EXISTS bookings_customer_id_order ON bookings (customer_id, id DESC);
