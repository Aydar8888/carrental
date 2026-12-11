ALTER TABLE bookings
    DROP CONSTRAINT ck_bookings_discount_bps,
    ALTER COLUMN discount_bps DROP DEFAULT,
    ALTER COLUMN discount_bps TYPE numeric(5, 2)
        USING (discount_bps::numeric / 100);

ALTER TABLE bookings RENAME discount_bps TO discount_pct;

ALTER TABLE bookings
    ALTER COLUMN discount_pct SET DEFAULT 0,
    ADD CONSTRAINT ck_bookings_discount_pct CHECK (discount_pct BETWEEN 0 AND 100);
