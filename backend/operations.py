"""Операции аренды и обслуживания автомобилей в PostgreSQL."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy.engine import Connection

from .auth import Actor, Customer, Identity, Staff
from .db import Db, RowData, one, page, problem, rows, scalar_id
from .models import (
    BookingFilters,
    BookingInput,
    ExtendInput,
    Id,
    IdResult,
    IssueInput,
    MaintenanceAction,
    MaintenanceFilters,
    MaintenanceInput,
    Page,
    PaymentInput,
    RentalFilters,
    ReturnInput,
)

router = APIRouter(tags=["Rental operations"])
BOOKING = """SELECT a.id, a.customer_id, a.car_id, a.branch_id, a.tariff_id, a.starts_at, a.ends_at,
                    a.status, a.daily_rate, a.deposit_amount, a.late_daily_rate, a.discount_pct, a.created_at
             FROM public.bookings AS a"""
RENTAL = """SELECT a.rental_id AS id, a.booking_id, a.car_id, a.branch_id, a.customer_id,
                   a.issued_at, a.returned_at, a.closed_at,
                   CASE WHEN a.closed_at IS NOT NULL THEN 'closed'
                        WHEN a.returned_at IS NOT NULL THEN 'awaiting_settlement'
                        ELSE 'on_rent' END AS state
            FROM analytics.rental_activity AS a"""
SCOPE = """(CAST(:own_customer AS bigint) IS NULL OR a.customer_id=:own_customer)
           AND (CAST(:own_branch AS bigint) IS NULL OR a.branch_id=:own_branch)"""
BOOKING_ORDER = {
    "-starts_at": "a.starts_at DESC, a.id DESC",
    "starts_at": "a.starts_at, a.id",
    "-id": "a.id DESC",
}
RENTAL_ORDER = {
    "-issued_at": "a.issued_at DESC, a.rental_id DESC",
    "issued_at": "a.issued_at, a.rental_id",
    "-id": "a.rental_id DESC",
}


def scope(actor: Actor) -> dict[str, int | None]:
    return {
        "own_customer": actor.customer_id,
        "own_branch": actor.branch_id if actor.role == "manager" else None,
    }


def scoped_booking(db: Connection, actor: Actor, booking_id: int) -> RowData:
    return one(db, f"{BOOKING} WHERE a.id=:id AND {SCOPE}", id=booking_id, **scope(actor))


def scoped_rental(db: Connection, actor: Actor, rental_id: int) -> RowData:
    return one(db, f"{RENTAL} WHERE a.rental_id=:id AND {SCOPE}", id=rental_id, **scope(actor))


@router.get("/bookings", response_model=Page)
def bookings(actor: Identity, db: Db, filters: Annotated[BookingFilters, Query()]) -> Page:
    return page(
        db,
        f"""{BOOKING} WHERE {SCOPE}
                AND (CAST(:status AS text) IS NULL OR a.status=:status)
                AND (CAST(:branch AS bigint) IS NULL OR a.branch_id=:branch)""",
        BOOKING_ORDER[filters.sort],
        filters,
        status=filters.status,
        branch=filters.branch_id,
        **scope(actor),
    )


@router.get("/bookings/{booking_id}")
def booking(booking_id: Id, actor: Identity, db: Db) -> RowData:
    result = scoped_booking(db, actor, booking_id)
    result["services"] = rows(
        db,
        """
        SELECT s.id, s.name, bs.daily_rate FROM public.booking_services AS bs
        JOIN public.services AS s ON s.id=bs.service_id WHERE bs.booking_id=:id ORDER BY s.id
    """,
        id=booking_id,
    )
    return result


@router.get("/bookings/{booking_id}/licenses")
def booking_licenses(booking_id: Id, actor: Staff, db: Db) -> list[RowData]:
    result = scoped_booking(db, actor, booking_id)
    return rows(
        db,
        "SELECT * FROM api_security.customer_licenses(:customer)",
        customer=result["customer_id"],
    )


@router.post("/bookings", status_code=201, response_model=IdResult)
def book(body: BookingInput, actor: Customer, db: Db) -> dict[str, int]:
    now = datetime.now(UTC)
    if body.starts_at < now or body.ends_at <= body.starts_at:
        raise problem(422, "invalid_booking_window")
    return scalar_id(
        db,
        "SELECT rental_ops.create_booking(:customer,:car_id,:tariff_id,:starts_at,:ends_at,CAST(:service_ids AS bigint[]))",
        customer=actor.customer_id,
        car_id=body.car_id,
        tariff_id=body.tariff_id,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        service_ids=body.service_ids,
    )


@router.post("/bookings/{booking_id}/extend", response_model=IdResult)
def extend(booking_id: Id, body: ExtendInput, actor: Customer, db: Db) -> dict[str, int]:
    scoped_booking(db, actor, booking_id)
    return scalar_id(
        db,
        "SELECT rental_ops.change_booking(:id,:customer,'extend',:ends_at)",
        id=booking_id,
        customer=actor.customer_id,
        ends_at=body.ends_at,
    )


@router.post("/bookings/{booking_id}/cancel", response_model=IdResult)
def cancel(booking_id: Id, actor: Customer, db: Db) -> dict[str, int]:
    scoped_booking(db, actor, booking_id)
    return scalar_id(
        db,
        "SELECT rental_ops.change_booking(:id,:customer,'cancel')",
        id=booking_id,
        customer=actor.customer_id,
    )


@router.post("/bookings/{booking_id}/expire", response_model=IdResult)
def expire(booking_id: Id, actor: Staff, db: Db) -> dict[str, int]:
    scoped_booking(db, actor, booking_id)
    return scalar_id(db, "SELECT rental_ops.change_booking(:id,NULL,'expire')", id=booking_id)


@router.post("/bookings/{booking_id}/issue", status_code=201, response_model=IdResult)
def issue(booking_id: Id, body: IssueInput, actor: Staff, db: Db) -> dict[str, int]:
    scoped_booking(db, actor, booking_id)
    return scalar_id(
        db,
        "SELECT rental_ops.issue_rental(:booking,:driver_license_id,:employee,NULL,:mileage_km,:notes)",
        booking=booking_id,
        employee=actor.employee_id,
        driver_license_id=body.driver_license_id,
        mileage_km=body.mileage_km,
        notes=body.notes,
    )


@router.get("/rentals", response_model=Page)
def rentals(actor: Identity, db: Db, filters: Annotated[RentalFilters, Query()]) -> Page:
    return page(
        db,
        f"""{RENTAL} WHERE {SCOPE}
                AND (CAST(:branch AS bigint) IS NULL OR a.branch_id=:branch)
                AND (CAST(:state AS text) IS NULL
                     OR (:state='closed' AND a.closed_at IS NOT NULL)
                     OR (:state='on_rent' AND a.returned_at IS NULL)
                     OR (:state='awaiting_settlement' AND a.returned_at IS NOT NULL AND a.closed_at IS NULL))""",
        RENTAL_ORDER[filters.sort],
        filters,
        branch=filters.branch_id,
        state=filters.state,
        **scope(actor),
    )


@router.get("/rentals/{rental_id}")
def rental(rental_id: Id, actor: Identity, db: Db) -> RowData:
    result = scoped_rental(db, actor, rental_id)
    result["balance"] = one(db, "SELECT * FROM rental_ops.rental_balance(:id)", id=rental_id)
    return result


@router.get("/rentals/{rental_id}/payments")
def payments(rental_id: Id, actor: Identity, db: Db) -> list[RowData]:
    scoped_rental(db, actor, rental_id)
    return rows(
        db,
        """SELECT id, kind, amount, posted_at, original_payment_id FROM public.payments
               WHERE rental_id=:id ORDER BY posted_at, id""",
        id=rental_id,
    )


@router.post("/rentals/{rental_id}/return", response_model=IdResult)
def receive(rental_id: Id, body: ReturnInput, actor: Staff, db: Db) -> dict[str, int]:
    scoped_rental(db, actor, rental_id)
    return scalar_id(
        db,
        "SELECT rental_ops.return_rental(:id,:employee,NULL,:mileage_km,:notes,:damage_amount)",
        id=rental_id,
        employee=actor.employee_id,
        mileage_km=body.mileage_km,
        notes=body.notes,
        damage_amount=body.damage_amount,
    )


@router.post("/rentals/{rental_id}/payments", status_code=201, response_model=IdResult)
def register_payment(rental_id: Id, body: PaymentInput, actor: Staff, db: Db) -> dict[str, int]:
    scoped_rental(db, actor, rental_id)
    return scalar_id(
        db,
        "SELECT rental_ops.register_payment(:id,:employee,:kind,:amount,:operation_key,:original_payment_id)",
        id=rental_id,
        employee=actor.employee_id,
        kind=body.kind,
        amount=body.amount,
        operation_key=body.operation_key,
        original_payment_id=body.original_payment_id,
    )


@router.post("/rentals/{rental_id}/close", response_model=IdResult)
def close(rental_id: Id, actor: Staff, db: Db) -> dict[str, int]:
    scoped_rental(db, actor, rental_id)
    return scalar_id(
        db,
        "SELECT rental_ops.close_rental(:id,:employee,NULL)",
        id=rental_id,
        employee=actor.employee_id,
    )


@router.get("/maintenance", response_model=Page)
def maintenance(actor: Staff, db: Db, filters: Annotated[MaintenanceFilters, Query()]) -> Page:
    return page(
        db,
        """SELECT m.id, m.car_id, m.kind, m.status, m.starts_at, m.ends_at, m.started_at, m.completed_at,
                      m.completed_mileage_km, m.cost_amount, m.note
               FROM public.maintenance AS m JOIN public.cars AS c ON c.id=m.car_id
               WHERE (CAST(:own_branch AS bigint) IS NULL OR c.branch_id=:own_branch)
                 AND (CAST(:car_id AS bigint) IS NULL OR m.car_id=:car_id)
                 AND (CAST(:status AS text) IS NULL OR m.status=:status)""",
        "m.starts_at DESC,m.id DESC",
        filters,
        own_branch=scope(actor)["own_branch"],
        car_id=filters.car_id,
        status=filters.status,
    )


@router.post("/maintenance", status_code=201, response_model=IdResult)
def plan_maintenance(body: MaintenanceInput, actor: Staff, db: Db) -> dict[str, int]:
    return scalar_id(
        db,
        "SELECT rental_ops.plan_maintenance(:car_id,:employee,:kind,:starts_at,:ends_at,:notes)",
        employee=actor.employee_id,
        car_id=body.car_id,
        kind=body.kind,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        notes=body.notes,
    )


@router.post("/maintenance/{maintenance_id}/actions", response_model=IdResult)
def maintenance_action(
    maintenance_id: Id, body: MaintenanceAction, actor: Staff, db: Db
) -> dict[str, int]:
    return scalar_id(
        db,
        "SELECT rental_ops.change_maintenance(:id,:employee,:action,NULL,:mileage_km,:cost)",
        id=maintenance_id,
        employee=actor.employee_id,
        action=body.action,
        mileage_km=body.mileage_km,
        cost=body.cost,
    )
