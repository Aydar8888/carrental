from ..core.database import load_sql, one
from ..core.types import DatabaseConnection, Row
from .schemas import Extension, Payment, Pickup, ReturnInspection


def issue(db: DatabaseConnection, booking_id: int, data: Pickup) -> Row:
    """Вызывает выдачу по брони и возвращает идентификатор аренды."""
    return one(
        "SELECT issue_with_deposit(%s, %s, %s, %s, %s) AS rental_id",
        (booking_id, data.employee_id, data.mileage, data.description, data.deposit),
        db=db,
    )


def return_car(db: DatabaseConnection, rental_id: int, data: ReturnInspection) -> Row:
    """Передаёт результаты осмотра и получает рассчитанный базой итоговый счёт."""
    return one(
        "SELECT return_car(%s, %s, %s, %s, %s) AS amount_due",
        (rental_id, data.employee_id, data.mileage, data.damage_fee, data.description),
        db=db,
    )


def pay(db: DatabaseConnection, rental_id: int, data: Payment) -> Row:
    """Передаёт сумму и способ оплаты и получает идентификатор платежа."""
    return one(
        "SELECT pay_rental(%s, %s, %s) AS payment_id",
        (rental_id, data.amount, data.method),
        db=db,
    )


def invoice(rental_id: int) -> Row:
    """Получает детализацию начислений и сведения об оплате закрытой аренды."""
    return one(load_sql("api/invoice.sql"), (rental_id,))


def extend(db: DatabaseConnection, rental_id: int, data: Extension) -> Row:
    """Передаёт обе даты окончания аренды и получает доплату за дополнительные сутки."""
    return one(
        "SELECT extend_rental(%s, %s, %s) AS additional_amount",
        (rental_id, data.expected_end, data.new_end),
        db=db,
    )


def refund(db: DatabaseConnection, rental_id: int) -> Row:
    """Вызывает возврат залога и получает сумму к возврату."""
    return one("SELECT refund_deposit(%s) AS refunded_amount", (rental_id,), db=db)


def deposit(rental_id: int) -> Row:
    """Определяет состояние залога по его размеру и времени возврата."""
    return one(
        """
        SELECT
            id AS rental_id,
            deposit,
            refunded_at,
            CASE
                WHEN deposit = 0 THEN 'none'
                WHEN refunded_at IS NULL THEN 'held'
                ELSE 'refunded'
            END AS status
        FROM rentals
        WHERE id = %s
        """,
        (rental_id,),
    )
