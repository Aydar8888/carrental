ALTER TABLE bookings
    DROP CONSTRAINT ck_bookings_discount_pct,
    ALTER COLUMN discount_pct DROP DEFAULT,
    ALTER COLUMN discount_pct TYPE integer
        USING ((discount_pct * 100)::integer);

ALTER TABLE bookings RENAME discount_pct TO discount_bps;

ALTER TABLE bookings
    ALTER COLUMN discount_bps SET DEFAULT 0,
    ADD CONSTRAINT ck_bookings_discount_bps CHECK (discount_bps BETWEEN 0 AND 10000);
