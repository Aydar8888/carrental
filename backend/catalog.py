"""Профили клиентов и управление справочниками."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response
from sqlalchemy.engine import Connection

from scripts.run_query import run_report

from .auth import Actor, Admin, Customer, Identity
from .db import Db, RowData, data, execute, one, page, problem, rows, scalar_id
from .models import (
    AvailableFilters,
    BranchChanges,
    BranchInput,
    CarChanges,
    CarFilters,
    CarInput,
    CustomerChanges,
    Id,
    IdResult,
    LicenseInput,
    Page,
    SearchFilters,
    TariffChanges,
    TariffFilters,
    TariffInput,
)

router = APIRouter(tags=["Catalog"])
CUSTOMER = "SELECT id, full_name, email, phone, created_at, is_active FROM public.customers"
CAR = """SELECT c.id, c.branch_id, c.category_id, c.vin, c.plate_number, c.make, c.model,
                c.mileage_km, c.commissioned_on, c.status
         FROM public.cars AS c JOIN public.branches AS branch ON branch.id = c.branch_id"""
BRANCH = "SELECT id, code, name, city, address, time_zone, is_active FROM public.branches"
TARIFF = """SELECT id, category_id, code, name, daily_rate, deposit_amount, late_daily_rate, is_active
            FROM public.tariffs"""
CAR_ORDER = {
    "id": "c.id",
    "-id": "c.id DESC",
    "make": "c.make, c.model, c.id",
    "mileage": "c.mileage_km, c.id",
    "-mileage": "c.mileage_km DESC, c.id",
}


def search(term: str | None) -> str:
    return f"%{term}%" if term else "%%"


def update_customer(
    db: Connection,
    customer_id: int,
    actor: Actor,
    changes: CustomerChanges | None = None,
    active: bool | None = None,
) -> dict[str, int]:
    return scalar_id(
        db,
        """SELECT api_security.update_customer(
               :id,:actor_customer,:actor_employee,:full_name,:email,:phone,:set_phone,:active
           )""",
        id=customer_id,
        actor_customer=actor.customer_id,
        actor_employee=actor.employee_id,
        full_name=changes.full_name if changes else None,
        email=changes.email.lower() if changes and changes.email else None,
        phone=changes.phone if changes else None,
        set_phone=changes is not None and "phone" in changes.model_fields_set,
        active=active,
    )


@router.get("/customers/me")
def customer_profile(actor: Customer, db: Db) -> RowData:
    return one(db, CUSTOMER + " WHERE id=:id", id=actor.customer_id)


@router.patch("/customers/me", response_model=IdResult)
def change_profile(body: CustomerChanges, actor: Customer, db: Db) -> dict[str, int]:
    return update_customer(db, actor.customer_id, actor, body)


@router.get("/customers/me/licenses")
def my_licenses(actor: Customer, db: Db) -> list[RowData]:
    return rows(
        db, "SELECT * FROM api_security.customer_licenses(:customer)", customer=actor.customer_id
    )


@router.post("/customers/me/licenses", status_code=201, response_model=IdResult)
def add_license(body: LicenseInput, actor: Customer, db: Db) -> dict[str, int]:
    return scalar_id(
        db,
        "SELECT api_security.add_license(:customer,:issuing_country,:license_number,:issued_on,:expires_on)",
        customer=actor.customer_id,
        **body.model_dump(),
    )


@router.get("/customers", response_model=Page)
def list_customers(actor: Admin, db: Db, filters: Annotated[SearchFilters, Query()]) -> Page:
    return page(
        db,
        CUSTOMER + " WHERE full_name ILIKE :search OR email ILIKE :search",
        "id",
        filters,
        search=search(filters.q),
    )


@router.get("/customers/{customer_id}")
def customer_detail(customer_id: Id, actor: Admin, db: Db) -> RowData:
    return one(db, CUSTOMER + " WHERE id=:id", id=customer_id)


@router.patch("/customers/{customer_id}", response_model=IdResult)
def edit_customer(customer_id: Id, body: CustomerChanges, actor: Admin, db: Db) -> dict[str, int]:
    return update_customer(db, customer_id, actor, body)


@router.delete("/customers/{customer_id}", status_code=204)
def archive_customer(customer_id: Id, actor: Admin, db: Db) -> Response:
    update_customer(db, customer_id, actor, active=False)
    return Response(status_code=204)


@router.get("/cars/available")
def availability(
    actor: Identity, db: Db, filters: Annotated[AvailableFilters, Query()]
) -> list[RowData]:
    now = datetime.now(UTC)
    if not now <= filters.starts_at < filters.ends_at:
        raise problem(422, "invalid_availability_window")
    result = run_report(db, 1, filters.model_dump() | {"as_of": now})
    return data([dict(row) for row in result.mappings()])


@router.get("/cars", response_model=Page)
def list_cars(actor: Identity, db: Db, filters: Annotated[CarFilters, Query()]) -> Page:
    return page(
        db,
        CAR
        + """ WHERE (CAST(:branch_id AS bigint) IS NULL OR c.branch_id=:branch_id)
                    AND (CAST(:category_id AS bigint) IS NULL OR c.category_id=:category_id)
                    AND (CAST(:status AS text) IS NULL OR c.status=:status)
                    AND (NOT :customer OR (c.status='active' AND branch.is_active))
                    AND (concat_ws(' ',c.make,c.model) ILIKE :search OR c.plate_number ILIKE :search)""",
        CAR_ORDER[filters.sort],
        filters,
        branch_id=filters.branch_id,
        category_id=filters.category_id,
        status=filters.status,
        customer=actor.role == "customer",
        search=search(filters.q),
    )


@router.get("/cars/{car_id}")
def car_detail(car_id: Id, actor: Identity, db: Db) -> RowData:
    return one(
        db,
        CAR + " WHERE c.id=:id AND (NOT :customer OR (c.status='active' AND branch.is_active))",
        id=car_id,
        customer=actor.role == "customer",
    )


def save_car(db: Connection, actor: Actor, car_id: int | None, **changes: object) -> dict[str, int]:
    params: dict[str, object] = dict.fromkeys(
        (
            "branch_id",
            "category_id",
            "vin",
            "plate_number",
            "make",
            "model",
            "mileage_km",
            "commissioned_on",
            "status",
        )
    )
    params.update(changes)
    return scalar_id(
        db,
        """SELECT api_security.save_car(:admin,:id,:branch_id,:category_id,:vin,:plate_number,
                                         :make,:model,:mileage_km,:commissioned_on,:status)""",
        admin=actor.employee_id,
        id=car_id,
        **params,
    )


@router.post("/cars", status_code=201, response_model=IdResult)
def create_car(body: CarInput, actor: Admin, db: Db) -> dict[str, int]:
    return save_car(db, actor, None, **body.model_dump())


@router.patch("/cars/{car_id}", response_model=IdResult)
def edit_car(car_id: Id, body: CarChanges, actor: Admin, db: Db) -> dict[str, int]:
    return save_car(db, actor, car_id, **body.model_dump(exclude_unset=True, exclude_none=True))


@router.delete("/cars/{car_id}", status_code=204)
def archive_car(car_id: Id, actor: Admin, db: Db) -> Response:
    save_car(db, actor, car_id, status="retired")
    return Response(status_code=204)


@router.get("/categories")
def categories(actor: Identity, db: Db) -> list[RowData]:
    return rows(
        db,
        "SELECT id, code, name, service_interval_km, service_interval_days FROM public.car_categories ORDER BY id",
    )


@router.get("/services")
def services(actor: Identity, db: Db) -> list[RowData]:
    return rows(
        db,
        """SELECT id, code, name, daily_rate, is_active FROM public.services
               WHERE NOT :customer OR is_active ORDER BY id""",
        customer=actor.role == "customer",
    )


def update_catalog(
    db: Connection,
    table: Literal["branches", "tariffs"],
    identifier: int,
    changes: dict[str, object],
) -> dict[str, int]:
    if not changes:
        raise problem(422, "empty_update")
    # Имена таблиц заданы в маршрутах, имена столбцов берутся из проверенных моделей запроса.
    assignments = ", ".join(f"{column}=:{column}" for column in changes)
    saved = execute(
        db,
        f"UPDATE public.{table} SET {assignments} WHERE id=:id RETURNING id",
        id=identifier,
        **changes,
    ).scalar_one_or_none()
    if saved is None:
        raise problem(404, "not_found")
    return {"id": saved}


@router.get("/branches", response_model=Page)
def branches(actor: Identity, db: Db, filters: Annotated[SearchFilters, Query()]) -> Page:
    return page(
        db,
        BRANCH
        + " WHERE (NOT :customer OR is_active) AND (name ILIKE :search OR city ILIKE :search)",
        "id",
        filters,
        customer=actor.role == "customer",
        search=search(filters.q),
    )


@router.get("/branches/{branch_id}")
def branch_detail(branch_id: Id, actor: Identity, db: Db) -> RowData:
    return one(
        db,
        BRANCH + " WHERE id=:id AND (NOT :customer OR is_active)",
        id=branch_id,
        customer=actor.role == "customer",
    )


@router.post("/branches", status_code=201, response_model=IdResult)
def create_branch(body: BranchInput, actor: Admin, db: Db) -> dict[str, int]:
    return scalar_id(
        db,
        """INSERT INTO public.branches (code,name,city,address,time_zone)
               VALUES (:code,:name,:city,:address,:time_zone) RETURNING id""",
        **body.model_dump(),
    )


@router.patch("/branches/{branch_id}", response_model=IdResult)
def edit_branch(branch_id: Id, body: BranchChanges, actor: Admin, db: Db) -> dict[str, int]:
    return update_catalog(
        db, "branches", branch_id, body.model_dump(exclude_unset=True, exclude_none=True)
    )


@router.delete("/branches/{branch_id}", status_code=204)
def archive_branch(branch_id: Id, actor: Admin, db: Db) -> Response:
    update_catalog(db, "branches", branch_id, {"is_active": False})
    return Response(status_code=204)


@router.get("/tariffs", response_model=Page)
def tariffs(actor: Identity, db: Db, filters: Annotated[TariffFilters, Query()]) -> Page:
    return page(
        db,
        TARIFF
        + """ WHERE (NOT :customer OR is_active)
                         AND (CAST(:is_active AS boolean) IS NULL OR is_active=:is_active)
                         AND (CAST(:category_id AS bigint) IS NULL OR category_id=:category_id)
                         AND (name ILIKE :search OR code ILIKE :search)""",
        "id",
        filters,
        customer=actor.role == "customer",
        category_id=filters.category_id,
        is_active=filters.is_active,
        search=search(filters.q),
    )


@router.get("/tariffs/{tariff_id}")
def tariff_detail(tariff_id: Id, actor: Identity, db: Db) -> RowData:
    return one(
        db,
        TARIFF + " WHERE id=:id AND (NOT :customer OR is_active)",
        id=tariff_id,
        customer=actor.role == "customer",
    )


@router.post("/tariffs", status_code=201, response_model=IdResult)
def create_tariff(body: TariffInput, actor: Admin, db: Db) -> dict[str, int]:
    return scalar_id(
        db,
        """INSERT INTO public.tariffs (category_id,code,name,daily_rate,deposit_amount,late_daily_rate)
               VALUES (:category_id,:code,:name,:daily_rate,:deposit_amount,:late_daily_rate) RETURNING id""",
        **body.model_dump(),
    )


@router.patch("/tariffs/{tariff_id}", response_model=IdResult)
def edit_tariff(tariff_id: Id, body: TariffChanges, actor: Admin, db: Db) -> dict[str, int]:
    return update_catalog(
        db, "tariffs", tariff_id, body.model_dump(exclude_unset=True, exclude_none=True)
    )


@router.delete("/tariffs/{tariff_id}", status_code=204)
def archive_tariff(tariff_id: Id, actor: Admin, db: Db) -> Response:
    update_catalog(db, "tariffs", tariff_id, {"is_active": False})
    return Response(status_code=204)
