WITH parameters AS (
    SELECT CAST(:starts_at AS timestamptz) AS starts_at, CAST(:ends_at AS timestamptz) AS ends_at,
           CAST(:as_of AS timestamptz) AS as_of, CAST(:branch_id AS bigint) AS branch_id,
           CAST(:category_id AS bigint) AS category_id
),
-- Сначала проверяем границы: обратный период нельзя передать в tstzrange.
requested AS (
    SELECT *, CASE WHEN starts_at < ends_at AND isfinite(starts_at) AND isfinite(ends_at)
                   THEN tstzrange(starts_at, ends_at, '[)') END AS period
    FROM parameters
)
SELECT c.id AS car_id, c.make, c.model, c.plate_number, b.id AS branch_id, b.name AS branch_name,
       cat.id AS category_id, cat.name AS category_name
FROM public.cars AS c
JOIN public.branches AS b ON b.id = c.branch_id
JOIN public.car_categories AS cat ON cat.id = c.category_id
CROSS JOIN requested AS p
WHERE p.period IS NOT NULL AND p.starts_at >= p.as_of
  AND c.status = 'active' AND b.is_active
  AND (p.branch_id IS NULL OR c.branch_id = p.branch_id)
  AND (p.category_id IS NULL OR c.category_id = p.category_id)
  AND NOT EXISTS (
      SELECT FROM public.bookings AS booking
      WHERE booking.car_id = c.id AND booking.status IN ('confirmed', 'fulfilled')
        AND tstzrange(booking.starts_at, booking.ends_at, '[)') && p.period
  )
  AND NOT EXISTS (
      SELECT FROM public.maintenance AS m
      WHERE m.car_id = c.id AND m.status IN ('planned', 'in_progress')
        AND (tstzrange(m.starts_at, m.ends_at, '[)') && p.period
             OR (m.status = 'in_progress' AND m.ends_at <= p.as_of))
  )
  -- Просроченная аренда блокирует машину до фактического возврата.
  AND NOT EXISTS (
      SELECT FROM public.rentals AS r JOIN public.bookings AS rb ON rb.id = r.booking_id
      WHERE r.car_id = c.id AND r.returned_at IS NULL
        AND (rb.ends_at <= p.as_of OR p.starts_at < rb.ends_at)
  )
ORDER BY b.id, cat.id, c.id;
