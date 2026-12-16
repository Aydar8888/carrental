from datetime import date

from fastapi import APIRouter, Query
from pydantic import PositiveInt

from ..core.crud import register
from ..core.pagination import PageQuery
from ..core.types import Row, SortOrder
from . import repository, service
from .schemas import Car, CarDetails, Maintenance

router = APIRouter()


@router.get("/cars/available")
def available(
    start: date,
    end: date,
    branch_id: PositiveInt | None = None,
    order: SortOrder = "asc",
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[Row]:
    """Подбирает свободные машины на период с возможностью выбрать филиал."""
    return service.available(start, end, branch_id, order, limit, offset)


register(router, "cars", Car, "plate_number", CarDetails)
register(router, "maintenance", Maintenance, "description")


@router.get("/branches")
def branches(page: PageQuery) -> list[Row]:
    """Показывает филиалы с поиском по названию."""
    return repository.branches(page)


@router.get("/categories")
def categories(page: PageQuery) -> list[Row]:
    """Показывает категории машин с сортировкой по суточной ставке."""
    return repository.categories(page)


@router.get("/branches/{branch_id}/employees")
def employees(branch_id: PositiveInt, page: PageQuery) -> list[Row]:
    """Возвращает сотрудников выбранного филиала с поиском по имени."""
    return repository.employees(branch_id, page)


@router.get("/cars/{car_id}/calendar")
def calendar(car_id: PositiveInt, start: date, end: date) -> list[Row]:
    """Показывает плановые брони и обслуживание машины до указанной даты, не включая её."""
    return service.calendar(car_id, start, end)
