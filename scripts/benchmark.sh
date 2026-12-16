#!/bin/bash
set -euo pipefail
rows=${1:-120000}
[[ $rows =~ ^[1-9][0-9]*$ && $rows -ge 100000 ]] || { echo 'Минимум 100000 броней' >&2; exit 1; }
{
    echo "BEGIN; CREATE SCHEMA bench; SET LOCAL search_path=bench,public; SET LOCAL rental.rows=$rows;"
    cat database/01_schema.sql database/migrations/001_booking_channel.sql database/02_issue_car.sql \
        database/03_return_car.sql database/05_views.sql scripts/catalog.sql scripts/benchmark.sql
    for stage in before after; do
        if [[ $stage = after ]]; then cat database/06_indexes.sql; fi
        for pass in 1 2 3 4; do
            for query in database/queries/0[234]_*.sql; do
                echo "\echo $stage $pass $query"
                echo 'EXPLAIN (ANALYZE, BUFFERS)'
                cat "$query"
            done
        done
    done
    echo 'ROLLBACK;'
} | docker compose exec -T db psql -X -U rental_owner -d car_rental -v ON_ERROR_STOP=1
