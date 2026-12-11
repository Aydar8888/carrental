-- Сначала возвращаем проверенные FK, затем снимаем заменявшие их триггеры.
ALTER TABLE public.bookings ADD CONSTRAINT fk_bookings_branch FOREIGN KEY (branch_id)
    REFERENCES public.branches (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE public.tariffs ADD CONSTRAINT fk_tariffs_category FOREIGN KEY (category_id)
    REFERENCES public.car_categories (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE public.rentals ADD CONSTRAINT fk_rentals_driver_license FOREIGN KEY (driver_license_id)
    REFERENCES public.driver_licenses (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE public.inspections ADD CONSTRAINT fk_inspections_employee FOREIGN KEY (employee_id)
    REFERENCES public.employees (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE public.payments ADD CONSTRAINT fk_payments_employee FOREIGN KEY (employee_id)
    REFERENCES public.employees (id) ON DELETE RESTRICT ON UPDATE RESTRICT;
ALTER TABLE public.payments ADD CONSTRAINT fk_payments_original FOREIGN KEY (rental_id, original_payment_id)
    REFERENCES public.payments (rental_id, id) ON DELETE RESTRICT ON UPDATE RESTRICT;

DROP FUNCTION rental_ops.capture_reference_snapshot() CASCADE;
DROP FUNCTION rental_ops.protect_reference() CASCADE;
DROP FUNCTION rental_ops.check_original_payment() CASCADE;
ALTER TABLE public.tariffs DROP COLUMN category_code_snapshot;
ALTER TABLE public.bookings DROP COLUMN branch_code_snapshot, DROP COLUMN branch_name_snapshot;
ALTER TABLE public.rentals DROP COLUMN license_country_snapshot, DROP COLUMN license_expiry_snapshot;
ALTER TABLE public.inspections DROP COLUMN employee_name_snapshot;
ALTER TABLE public.payments DROP COLUMN employee_name_snapshot;
