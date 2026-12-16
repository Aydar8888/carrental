#!/bin/sh
set -eu
test -r "$1"
# CSV передаётся как данные через серверный COPY, без подстановки в SQL.
file="/tmp/customers-$$.csv"
trap 'docker compose exec -T --user postgres db rm -f "$file"' EXIT
docker compose exec -T --user postgres db sh -c 'umask 077; cat > "$1"' sh "$file" < "$1"
docker compose exec -T db psql -X -U rental_owner -d car_rental -v ON_ERROR_STOP=1 -1 \
  -c 'CREATE TEMP TABLE incoming(row_no INTEGER GENERATED ALWAYS AS IDENTITY, full_name TEXT, phone TEXT, email TEXT) ON COMMIT DROP' \
  -c "COPY incoming(full_name,phone,email) FROM '$file' WITH (FORMAT csv, HEADER MATCH)" \
  -f - < scripts/load_customers.sql
