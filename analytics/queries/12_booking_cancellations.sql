SELECT s.car_id, c.make, c.model, s.branch_id, s.mileage_km, s.last_service_at,
       s.next_service_km, s.next_service_on, s.service_scheduled,
       s.mileage_km >= s.next_service_km AS due_by_mileage,
       CAST(:as_of_date AS date) >= s.next_service_on AS due_by_date
FROM analytics.car_service_status AS s JOIN public.cars AS c ON c.id = s.car_id
WHERE s.status = 'active'
  AND (s.mileage_km >= s.next_service_km OR CAST(:as_of_date AS date) >= s.next_service_on)
ORDER BY s.service_scheduled, s.next_service_on, s.car_id;
