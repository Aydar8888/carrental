ALTER TABLE bookings ADD COLUMN channel VARCHAR(12) NOT NULL DEFAULT 'office'
    CHECK (channel IN ('office', 'phone'));
