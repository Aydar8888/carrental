WITH report_period AS (
    SELECT CAST(:date_from AS date)::timestamp AT TIME ZONE 'UTC' AS starts_at,
           least(CAST(:date_to AS date)::timestamp AT TIME ZONE 'UTC', CAST(:as_of AS timestamptz)) AS ends_at
),
-- Период машины начинается не раньше даты ввода в парк.
fleet AS (
    SELECT car.id AS car_id, car.branch_id,
           greatest(period.starts_at, car.commissioned_on::timestamp AT TIME ZONE 'UTC') AS starts_at,
           period.ends_at
    FROM public.cars AS car
    CROSS JOIN report_period AS period
    WHERE car.status = 'active'
      AND period.starts_at < period.ends_at
      AND (car.commissioned_on::timestamp AT TIME ZONE 'UTC') < period.ends_at
),
-- Пересечение диапазонов оставляет только время аренды внутри периода машины.
rental_overlaps AS (
    SELECT fleet.car_id,
           tstzrange(rental.issued_at, rental.returned_at, '[)')
               * tstzrange(fleet.starts_at, fleet.ends_at, '[)') AS overlap
    FROM fleet
    JOIN public.rentals AS rental ON rental.car_id = fleet.car_id
    WHERE tstzrange(rental.issued_at, rental.returned_at, '[)')
        && tstzrange(fleet.starts_at, fleet.ends_at, '[)')
),
rented_per_car AS (
    SELECT car_id, sum(extract(epoch FROM upper(overlap) - lower(overlap))) AS rented_seconds
    FROM rental_overlaps
    GROUP BY car_id
),
summary AS (
    SELECT fleet.branch_id, count(*) AS cars,
           coalesce(sum(extract(epoch FROM fleet.ends_at - fleet.starts_at)), 0) AS fleet_seconds,
           coalesce(sum(rented.rented_seconds), 0) AS rented_seconds
    FROM fleet
    LEFT JOIN rented_per_car AS rented ON rented.car_id = fleet.car_id
    GROUP BY GROUPING SETS ((fleet.branch_id), ()) -- По филиалам и по всей сети.
)
SELECT summary.branch_id, coalesce(branch.name, 'Вся сеть') AS branch_name, summary.cars,
       round(summary.fleet_seconds / 3600, 2) AS fleet_hours,
       round(summary.rented_seconds / 3600, 2) AS rented_hours,
       round(100 * summary.rented_seconds / nullif(summary.fleet_seconds, 0), 2) AS utilization_pct
FROM summary
LEFT JOIN public.branches AS branch ON branch.id = summary.branch_id
ORDER BY summary.branch_id NULLS FIRST;
