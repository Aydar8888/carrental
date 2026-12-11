CREATE INDEX ix_bookings_customer ON public.bookings (customer_id);

CREATE INDEX ix_rentals_car_actual_period ON public.rentals USING gist (
    car_id, tstzrange(issued_at, returned_at, '[)')
);

CREATE INDEX ix_payments_rental_cash_posted ON public.payments (posted_at)
INCLUDE (rental_id, kind, amount)
WHERE kind IN ('rental_payment', 'rental_refund');

CREATE INDEX ix_maintenance_last_scheduled ON public.maintenance
    (car_id, completed_at DESC, id DESC)
INCLUDE (completed_mileage_km)
WHERE kind = 'scheduled_service' AND status = 'completed';

CREATE INDEX ix_bookings_branch_created ON public.bookings (branch_id, created_at)
INCLUDE (id, status);
