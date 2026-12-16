from fastapi import APIRouter
from pydantic import PositiveInt

from ..core.crud import register
from ..core.types import Row
from . import repository, service
from .schemas import Customer, License, Registration

router = APIRouter()
register(router, "customers", Customer, "full_name")
register(router, "driver_licenses", License, "license_number")


@router.post("/registrations", status_code=201)
def register_driver(data: Registration) -> Row:
    """Регистрирует клиента и его водительское удостоверение одной транзакцией."""
    return service.register_driver(data)


@router.get("/customers/{customer_id}/summary")
def summary(customer_id: PositiveInt) -> Row:
    """Показывает срок действия прав, количество броней, оплаты и долги клиента."""
    return repository.summary(customer_id)
