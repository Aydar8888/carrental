from ..core.database import transaction
from ..core.exceptions import InvalidInput
from ..core.types import Row
from . import repository
from .schemas import Booking, Reschedule


def book(data: Booking) -> Row:
    """Проверяет порядок дат и оформляет бронь вместе с услугами в одной транзакции."""
    if data.end_date <= data.start_date:
        raise InvalidInput("Дата возврата должна быть позже даты выдачи")
    with transaction() as db:
        return repository.book(db, data)


def cancel(booking_id: int) -> Row:
    """Отменяет бронь и формирует подтверждение для клиента API."""
    with transaction() as db:
        repository.cancel(db, booking_id)
    return {"booking_id": booking_id, "cancelled": True}


def reschedule(booking_id: int, data: Reschedule) -> Row:
    """Проверяет новый период и передаёт исходные даты для защиты от одновременных изменений."""
    if data.end_date <= data.start_date:
        raise InvalidInput("Проверьте даты переноса")
    with transaction() as db:
        return repository.reschedule(db, booking_id, data)
