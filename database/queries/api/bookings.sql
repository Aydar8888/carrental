SELECT *
FROM booking_details
WHERE (%(customer_id)s::int IS NULL OR customer_id = %(customer_id)s)
  AND (%(status)s::text IS NULL OR status = %(status)s)
ORDER BY booking_id {order}
LIMIT %(limit)s OFFSET %(offset)s
