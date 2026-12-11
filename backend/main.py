"""Приложение CarRental на FastAPI."""

import logging
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from secrets import token_urlsafe

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, OperationalError

from . import auth, catalog, operations, reports
from .db import Db, Settings, execute

logger = logging.getLogger(__name__)


async def validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    issues = [{key: entry[key] for key in ("loc", "type", "msg")} for entry in error.errors()]
    return JSONResponse(
        status_code=422, content={"detail": {"code": "invalid_request", "issues": issues}}
    )


async def database_error(request: Request, error: DBAPIError) -> JSONResponse:
    original = error.orig
    state = getattr(original, "sqlstate", None)
    message = getattr(getattr(original, "diag", None), "message_primary", "")
    if state in {"P0001", "P0002", "22023"} and re.fullmatch(
        r"[a-z][a-z0-9_]{2,80}", message or ""
    ):
        if message in {
            "employee_not_authorized",
            "customer_not_authorized",
            "booking_not_authorized",
        }:
            status = 403
        else:
            status = {"P0001": 409, "P0002": 404, "22023": 422}[state]
        code = message
    elif state == "23P01":
        constraint = getattr(getattr(original, "diag", None), "constraint_name", None)
        status = 409
        code = (
            "actual_rental_period_conflict"
            if constraint == "ex_rentals_car_actual_period"
            else "booking_period_conflict"
        )
    elif state == "23505":
        status = 409
        code = (
            "payment_key_conflict"
            if message == "payment_key_conflict"
            else "duplicate_or_conflicting_record"
        )
    elif state == "23503":
        status, code = 409, "related_record_conflict"
    elif state in {"23514", "23502", "22003", "22001", "22007", "22008"}:
        status, code = 422, "domain_validation_failed"
    elif state in {"40P01", "40001", "55P03"}:
        status, code = 409, "transaction_conflict"
    elif error.connection_invalidated or (isinstance(error, OperationalError) and state is None):
        status, code = 503, "database_unavailable"
    else:
        logger.error("CarRental database error (SQLSTATE %s)", state)
        status, code = 500, "database_error"
    return JSONResponse(status_code=status, content={"detail": {"code": code}})


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime = settings or Settings.from_environment()
        engine = runtime.engine()
        try:
            app.state.engine = engine
            app.state.jwt_secret = runtime.jwt_secret
            app.state.dummy_password = auth.passwords.hash(token_urlsafe(24))
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="CarRental API", version="1.0.0", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(DBAPIError, database_error)
    for router in (auth.router, catalog.router, operations.router, reports.router):
        app.include_router(router, prefix="/api/v1")

    @app.get("/health", tags=["Service"])
    def health(db: Db) -> dict[str, str]:
        execute(db, "SELECT 1").scalar_one()
        return {"status": "ok"}

    return app


app = create_app()
