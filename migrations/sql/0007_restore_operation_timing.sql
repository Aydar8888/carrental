ALTER TABLE public.payments ALTER COLUMN posted_at SET DEFAULT now();

ALTER TABLE public.rentals DROP CONSTRAINT ex_rentals_car_actual_period;

CREATE INDEX ix_rentals_car_actual_period ON public.rentals USING gist
           (car_id, tstzrange(issued_at, returned_at, '[)'));
