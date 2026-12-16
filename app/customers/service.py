from ..core.database import transaction
from ..core.types import Row
from . import repository
from .schemas import Registration


def register_driver(data: Registration) -> Row:
    """Создаёт клиента и права в общей транзакции с откатом при ошибке любой вставки."""
    with transaction() as db:
        customer = repository.create_customer(db, data.customer)
        return repository.create_license(db, customer["id"], data.license)
