SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
PSQL = docker compose exec -T db psql -X -U rental_owner -d car_rental -v ON_ERROR_STOP=1
FILE = database/01_schema.sql
CSV = scripts/customers.csv
ROWS = 120000
MIGRATION = database/migrations/001_booking_channel.sql
ADDONS = $(MIGRATION) database/04_operations.sql database/05_views.sql database/06_indexes.sql
CORE = database/01_schema.sql database/02_issue_car.sql database/03_return_car.sql $(ADDONS)
ACCESS = database/07_access.sql scripts/password.sql database/migrations/002_reschedule.sql database/migrations/003_auth.sql database/migrations/004_pricing.sql database/migrations/005_api_indexes.sql
TEST_DB = $(PSQL) -c 'BEGIN; CREATE SCHEMA return_test; SET LOCAL search_path TO return_test,public;' -f - -c 'ROLLBACK;'

.PHONY: env up down sql run init upgrade demo seed check tables test-issue test-return test test-migration refresh import benchmark race reports
up: env
	docker compose up -d --wait db
env:
	sh scripts/env.sh
down:
	docker compose --profile api down
sql: up
	docker compose exec db psql -X -U rental_owner -d car_rental
run: up
	$(PSQL) -1 -f - < "$(FILE)"
init: up
	cat $(CORE) $(ACCESS) | $(PSQL) -1 -f -
upgrade: up
	cat $(ADDONS) $(ACCESS) | $(PSQL) -1 -f -
demo: up
	cat $(CORE) $(ACCESS) scripts/catalog.sql scripts/seed.sql | $(PSQL) -1 -f -
seed: up
	cat scripts/empty.sql scripts/catalog.sql scripts/seed.sql | $(PSQL) -1 -f -
check: up
	cat $(CORE) | $(TEST_DB)
tables: up
	$(PSQL) -c '\dt public.*'
test-issue: up
	cat $(CORE) tests/issue_car.sql | $(TEST_DB)
test-return: up
	cat $(CORE) tests/issue_car.sql tests/return_car.sql | $(TEST_DB)
test-migration: up
	cat database/01_schema.sql scripts/catalog.sql tests/migration.sql $(MIGRATION) tests/assert_migration.sql | $(TEST_DB)
test: test-migration
	{ cat $(CORE) tests/issue_car.sql tests/return_car.sql tests/analytics.sql; \
	  echo 'CREATE TEMP TABLE report_month AS'; cat database/queries/07_monthly.sql; \
	  echo 'CREATE TEMP TABLE report_fleet AS'; cat database/queries/08_fleet.sql; \
	  echo 'CREATE TEMP TABLE report_channels AS'; cat database/queries/09_channels.sql; \
	  cat tests/assert_reports.sql tests/crud.sql tests/import.sql scripts/load_customers.sql tests/assert_import.sql; } | $(TEST_DB)
refresh: up
	$(PSQL) -c 'REFRESH MATERIALIZED VIEW CONCURRENTLY monthly_revenue'
import: up
	sh scripts/import.sh "$(CSV)"
benchmark: up
	bash scripts/benchmark.sh "$(ROWS)"
race: up
	python3 scripts/concurrency.py
reports: up
	cat database/queries/*.sql | $(PSQL)

.PHONY: test-access
test-access: up
	$(PSQL) -1 -f - < tests/access.sql

.PHONY: api
api: env
	docker compose up -d --build --wait api

.PHONY: migrate-reschedule
migrate-reschedule: up
	$(PSQL) -1 -f - < database/migrations/002_reschedule.sql

.PHONY: test-reschedule
test-reschedule: up
	$(PSQL) -f - < tests/reschedule.sql

.PHONY: migrate-auth admin
migrate-auth: up
	$(PSQL) -1 -f - < database/migrations/003_auth.sql
admin: api
	docker compose exec api python -m app.auth.bootstrap

.PHONY: test-auth
test-auth: up
	$(PSQL) -f - < tests/auth.sql

.PHONY: migrate-pricing test-pricing
migrate-pricing: up
	$(PSQL) -1 -f - < database/migrations/004_pricing.sql
test-pricing: up
	$(PSQL) -f - < tests/pricing.sql

.PHONY: test-integration
test-integration:
	bash scripts/integration.sh $(CORE) $(ACCESS) scripts/catalog.sql

.PHONY: test-concurrency
test-concurrency:
	TEST_RUNNER=concurrency bash scripts/integration.sh $(CORE) $(ACCESS) scripts/catalog.sql

.PHONY: migrate-indexes benchmark-api
migrate-indexes: up
	$(PSQL) -1 -f - < database/migrations/005_api_indexes.sql
benchmark-api:
	python3 scripts/benchmark_api.py

.PHONY: audit-demo
audit-demo: up
	$(PSQL) -f - < tests/audit_demo.sql

.PHONY: quality
quality:
	python3 -m ruff check app scripts tests
	python3 -m ruff format --check app scripts tests
	python3 -m mypy app scripts tests
	python3 -m unittest discover -s tests -p 'test_*.py'
	python3 -m tests.api_contract
	python3 -m tests.auth_contract

.PHONY: first-start verify
first-start: demo
	$(MAKE) admin

verify: env
	docker compose --profile api config -q
	$(MAKE) test-integration
	$(MAKE) test-concurrency
