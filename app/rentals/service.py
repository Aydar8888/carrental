from ..core.database import transaction
from ..core.exceptions import InvalidInput
from ..core.types import Row
from . import repository
from .schemas import Extension, Payment, Pickup, ReturnInspection


def issue(booking_id: int, data: Pickup) -> Row:
    """Объединяет выдачу, осмотр и регистрацию залога в одной транзакции."""
    with transaction() as db:
        return repository.issue(db, booking_id, data)


def return_car(rental_id: int, data: ReturnInspection) -> Row:
    """Проводит возврат и итоговый осмотр в одной транзакции."""
    with transaction() as db:
        return repository.return_car(db, rental_id, data)


def pay(rental_id: int, data: Payment) -> Row:
    """Регистрирует платёж в транзакции с проверкой суммы на стороне базы."""
    with transaction() as db:
        return repository.pay(db, rental_id, data)


def extend(rental_id: int, data: Extension) -> Row:
    """Проверяет увеличение срока и передаёт ожидаемую дату для контроля изменений."""
    if data.new_end <= data.expected_end:
        raise InvalidInput("Новая дата должна быть позже текущей")
    with transaction() as db:
        return repository.extend(db, rental_id, data)


def refund(rental_id: int) -> Row:
    """Оформляет возврат залога в отдельной транзакции."""
    with transaction() as db:
        return repository.refund(db, rental_id)
