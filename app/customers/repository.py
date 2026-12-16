from ..core.database import load_sql, one
from ..core.types import DatabaseConnection, Row
from .schemas import Customer, LicenseData


def create_customer(db: DatabaseConnection, data: Customer) -> Row:
    """Вставляет данные клиента и возвращает ключ для привязки удостоверения."""
    return one(
        """
        INSERT INTO customers (full_name, phone, email)
        VALUES (%s, %s, %s)
        RETURNING id
        """,
        (data.full_name, data.phone, data.email),
        db=db,
    )


def create_license(db: DatabaseConnection, customer_id: int, data: LicenseData) -> Row:
    """Сохраняет удостоверение и возвращает идентификаторы клиента и документа."""
    return one(
        """
        INSERT INTO driver_licenses (customer_id, license_number, issue_date, expiry_date)
        VALUES (%s, %s, %s, %s)
        RETURNING customer_id, id AS license_id
        """,
        (customer_id, data.license_number, data.issue_date, data.expiry_date),
        db=db,
    )


def summary(customer_id: int) -> Row:
    """Выбирает сводку по клиенту, включая клиентов без аренд и платежей."""
    return one(load_sql("api/summary.sql"), (customer_id,))
