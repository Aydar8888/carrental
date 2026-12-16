#!/usr/bin/env bash
set -euo pipefail
project="car-rental-test-$(openssl rand -hex 6)"
TEST_OWNER_PASSWORD=$(openssl rand -hex 24)
TEST_APP_PASSWORD=$(openssl rand -hex 24)
TEST_JWT_SECRET=$(openssl rand -hex 32)
export TEST_OWNER_PASSWORD TEST_APP_PASSWORD TEST_JWT_SECRET
compose=(docker compose --env-file /dev/null -p "$project" -f compose.test.yaml)
cleanup() {
    "${compose[@]}" down --volumes
}
"${compose[@]}" config -q
docker info >/dev/null
trap cleanup EXIT
"${compose[@]}" up -d --wait test-db
cat "$@" | "${compose[@]}" exec -T test-db psql -X -1 -v ON_ERROR_STOP=1 -U rental_owner -d car_rental_test -f -
"${compose[@]}" run --rm --build --no-deps integration python -u "${TEST_RUNNER:-integration}.py"
