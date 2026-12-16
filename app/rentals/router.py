from fastapi import APIRouter
from pydantic import PositiveInt

from ..core.types import Row
from . import repository, service
from .schemas import Extension, Payment, Pickup, ReturnInspection

router = APIRouter()


@router.post("/bookings/{booking_id}/issue", status_code=201)
def issue(booking_id: PositiveInt, data: Pickup) -> Row:
    """Оформляет выдачу автомобиля с осмотром и необязательным залогом."""
    return service.issue(booking_id, data)


@router.post("/rentals/{rental_id}/return")
def return_car(rental_id: PositiveInt, data: ReturnInspection) -> Row:
    """Регистрирует возврат машины и показывает итоговую сумму к оплате."""
    return service.return_car(rental_id, data)


@router.post("/rentals/{rental_id}/payments", status_code=201)
def pay(rental_id: PositiveInt, data: Payment) -> Row:
    """Регистрирует полную оплату закрытой аренды."""
    return service.pay(rental_id, data)


@router.get("/rentals/{rental_id}/invoice")
def invoice(rental_id: PositiveInt) -> Row:
    """Показывает детализацию счёта после возврата автомобиля."""
    return repository.invoice(rental_id)


@router.post("/rentals/{rental_id}/extend")
def extend(rental_id: PositiveInt, data: Extension) -> Row:
    """Продлевает аренду по согласованной ставке и возвращает сумму доплаты."""
    return service.extend(rental_id, data)


@router.get("/rentals/{rental_id}/deposit")
def deposit(rental_id: PositiveInt) -> Row:
    """Показывает размер залога и состояние его возврата."""
    return repository.deposit(rental_id)


@router.post("/rentals/{rental_id}/deposit/refund")
def refund(rental_id: PositiveInt) -> Row:
    """Фиксирует однократный возврат залога после оплаты аренды."""
    return service.refund(rental_id)
