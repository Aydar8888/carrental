WITH reference_time AS (
    SELECT %s::timestamptz AS as_of
),
service_totals AS (
    SELECT booking_id, sum(daily_rate) AS daily_total
    FROM public.booking_services GROUP BY booking_id
),
expected AS (
    SELECT r.id, r.returned_at, r.closed_at, r.issued_at, b.deposit_amount,
           ceil(extract(epoch FROM (b.ends_at - b.starts_at)) / 86400) * b.daily_rate AS base,
           ceil(extract(epoch FROM (b.ends_at - b.starts_at)) / 86400) * coalesce(s.daily_total, 0) AS services,
           b.discount_pct,
           CASE WHEN r.returned_at > b.ends_at
                THEN ceil(extract(epoch FROM (r.returned_at - b.ends_at)) / 86400) * b.late_daily_rate
                ELSE 0 END AS late_fee
    FROM public.rentals AS r
    JOIN public.bookings AS b ON b.id = r.booking_id
    LEFT JOIN service_totals AS s ON s.booking_id = b.id
),
charges AS (
    SELECT rental_id, sum(CASE WHEN kind = 'discount' THEN -amount ELSE amount END) AS total,
           max(amount) FILTER (WHERE kind = 'base') AS base,
           coalesce(max(amount) FILTER (WHERE kind = 'services'), 0) AS services,
           coalesce(max(amount) FILTER (WHERE kind = 'discount'), 0) AS discount,
           coalesce(max(amount) FILTER (WHERE kind = 'late_fee'), 0) AS late_fee
    FROM public.rental_charges GROUP BY rental_id
),
payments AS (
    SELECT rental_id,
           coalesce(sum(CASE kind WHEN 'rental_payment' THEN amount WHEN 'rental_refund' THEN -amount END), 0) AS paid,
           coalesce(sum(amount) FILTER (WHERE kind = 'deposit_received'), 0) AS deposit_received,
           coalesce(sum(amount) FILTER (WHERE kind = 'deposit_refund'), 0) AS deposit_returned,
           max(posted_at) AS latest_payment
    FROM public.payments GROUP BY rental_id
),
refund_totals AS (
    SELECT original_payment_id, sum(amount) AS amount
    FROM public.payments WHERE original_payment_id IS NOT NULL GROUP BY original_payment_id
),
mileage_events AS (
    SELECT r.car_id, i.inspected_at AS at, i.mileage_km AS mileage
    FROM public.inspections AS i JOIN public.rentals AS r ON r.id = i.rental_id
    UNION ALL
    SELECT car_id, completed_at, completed_mileage_km FROM public.maintenance WHERE status = 'completed'
),
ordered_mileage AS (
    SELECT car_id, mileage, lag(mileage) OVER (PARTITION BY car_id ORDER BY at, mileage) AS previous
    FROM mileage_events
),
latest_mileage AS (
    SELECT car_id, max(mileage) AS maximum FROM mileage_events GROUP BY car_id
),
vehicle_use AS (
    SELECT car_id, issued_at AS starts_at, coalesce(returned_at, 'infinity'::timestamptz) AS ends_at
    FROM public.rentals
    UNION ALL
    SELECT car_id, started_at, coalesce(completed_at, 'infinity'::timestamptz)
    FROM public.maintenance WHERE status IN ('completed', 'in_progress')
),
ordered_use AS (
    SELECT starts_at, lag(ends_at) OVER (PARTITION BY car_id ORDER BY starts_at, ends_at) AS previous_end
    FROM vehicle_use
)
SELECT 'booking lifecycle' AS violation WHERE EXISTS (
    SELECT FROM public.bookings AS b LEFT JOIN public.rentals AS r ON r.booking_id = b.id
    WHERE (b.status = 'fulfilled') <> (r.id IS NOT NULL)
       OR (r.id IS NOT NULL AND (r.issued_at < b.starts_at OR r.issued_at >= b.ends_at))
)
UNION ALL
SELECT 'pickup and return inspections' WHERE EXISTS (
    SELECT FROM public.rentals AS r
    LEFT JOIN public.inspections AS pickup ON pickup.rental_id = r.id AND pickup.kind = 'pickup'
    LEFT JOIN public.inspections AS handover ON handover.rental_id = r.id AND handover.kind = 'return'
    WHERE pickup.inspected_at IS DISTINCT FROM r.issued_at
       OR handover.inspected_at IS DISTINCT FROM r.returned_at
)
UNION ALL
SELECT 'rental pricing' WHERE EXISTS (
    SELECT FROM expected AS e LEFT JOIN charges AS c ON c.rental_id = e.id
    WHERE c.base IS DISTINCT FROM e.base OR c.services IS DISTINCT FROM e.services
       OR c.discount IS DISTINCT FROM round((e.base + e.services) * e.discount_pct / 100, 2)
       OR c.late_fee IS DISTINCT FROM e.late_fee
)
UNION ALL
SELECT 'rental settlement' WHERE EXISTS (
    SELECT FROM expected AS e
    LEFT JOIN charges AS c ON c.rental_id = e.id LEFT JOIN payments AS p ON p.rental_id = e.id
    WHERE coalesce(p.deposit_received, 0) <> e.deposit_amount
       OR p.deposit_returned > p.deposit_received
       OR (e.closed_at IS NOT NULL AND (
           coalesce(p.paid, 0) <> c.total OR coalesce(p.deposit_returned, 0) <> e.deposit_amount
           OR p.latest_payment > e.closed_at
       ))
       OR (e.returned_at IS NULL AND p.deposit_returned > 0)
)
UNION ALL
SELECT 'payment refunds' WHERE EXISTS (
    SELECT FROM refund_totals AS f JOIN public.payments AS p ON p.id = f.original_payment_id
    WHERE f.amount > p.amount
) OR EXISTS (
    SELECT FROM public.payments AS refund JOIN public.payments AS original ON refund.original_payment_id = original.id
    WHERE (refund.kind = 'deposit_refund' AND original.kind <> 'deposit_received')
       OR (refund.kind = 'rental_refund' AND original.kind <> 'rental_payment')
       OR refund.posted_at < original.posted_at
)
UNION ALL
SELECT 'vehicle mileage history' WHERE EXISTS (
    SELECT FROM ordered_mileage WHERE mileage < previous
) OR EXISTS (
    SELECT FROM public.cars AS c LEFT JOIN latest_mileage AS m ON m.car_id = c.id
    WHERE c.mileage_km <> greatest(c.commissioned_mileage_km, m.maximum)
)
UNION ALL
SELECT 'overlapping actual vehicle use' WHERE EXISTS (
    SELECT FROM ordered_use WHERE starts_at < previous_end
)
UNION ALL
SELECT 'snapshot date' WHERE EXISTS (
    SELECT FROM public.bookings CROSS JOIN reference_time
    WHERE created_at > as_of OR (status = 'expired' AND ends_at > as_of)
       OR (status = 'confirmed' AND ends_at <= as_of)
) OR EXISTS (
    SELECT FROM public.rentals CROSS JOIN reference_time
    WHERE issued_at > as_of OR returned_at > as_of OR closed_at > as_of
) OR EXISTS (
    SELECT FROM public.maintenance CROSS JOIN reference_time
    WHERE started_at > as_of OR completed_at > as_of
) OR EXISTS (
    SELECT FROM public.payments CROSS JOIN reference_time WHERE posted_at > as_of
);
