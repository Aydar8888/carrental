"""Доступ администратора к SQL-отчётам."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Path, Query

from scripts.run_query import PERIOD_REPORTS, run_report

from .auth import Admin
from .db import Db, RowData, data, problem
from .models import ReportFilters

router = APIRouter(prefix="/reports", tags=["Analytics"])


@router.get("/{number}")
def report(
    number: Annotated[int, Path(ge=1, le=15)],
    actor: Admin,
    db: Db,
    filters: Annotated[ReportFilters, Query()],
) -> list[RowData]:
    now = datetime.now(UTC)
    as_of = filters.as_of or now
    if number in PERIOD_REPORTS:
        if (
            filters.date_from is None
            or filters.date_to is None
            or filters.date_from >= filters.date_to
        ):
            raise problem(422, "invalid_report_period")
        if number == 10 and (filters.date_from.day != 1 or filters.date_to.day != 1):
            raise problem(422, "month_boundaries_required")
    if number == 1 and (
        filters.starts_at is None
        or filters.ends_at is None
        or not as_of <= filters.starts_at < filters.ends_at
    ):
        raise problem(422, "invalid_availability_window")
    if number == 2 and filters.customer_id is None:
        raise problem(422, "customer_id_required")
    parameters = filters.model_dump() | {
        "as_of": as_of,
        "as_of_date": filters.as_of_date or now.date(),
        "row_limit": filters.limit,
        "row_offset": filters.offset,
    }
    result = run_report(db, number, parameters)
    return data([dict(row) for row in result.mappings()])
