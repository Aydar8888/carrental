from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .actor import actor_id
from .config import database_settings
from .exceptions import Conflict, DatabaseUnavailable, Forbidden, InvalidInput, NotFound
from .types import DatabaseConnection, QueryParams, Row

QUERY_DIRECTORY = Path(__file__).resolve().parents[2] / "database" / "queries"


@cache
def load_sql(filename: str) -> str:
    """Загружает SQL из каталога запросов и кеширует текст до перезапуска приложения."""
    return (QUERY_DIRECTORY / filename).read_text(encoding="utf-8")


def direction(order: str) -> str:
    """Проверяет направление сортировки перед подстановкой в ORDER BY."""
    if order not in ("asc", "desc"):
        raise InvalidInput("Неизвестный порядок сортировки")
    return order.upper()


@contextmanager
def transaction() -> Iterator[DatabaseConnection]:
    """Открывает транзакцию с автором действия и переводит ошибки PostgreSQL в ошибки приложения."""
    try:
        with psycopg.connect(**database_settings(), row_factory=dict_row) as connection:
            actor = actor_id.get()
            if actor is not None:
                connection.execute("SELECT set_config('rental.actor', %s, true)", (str(actor),))
            yield connection
    except psycopg.errors.InsufficientPrivilege as error:
        raise Forbidden("Операция недоступна для этого сотрудника") from error
    except (psycopg.IntegrityError, psycopg.errors.RaiseException) as error:
        raise Conflict(error.diag.message_primary) from error
    except psycopg.DataError as error:
        raise InvalidInput("Недопустимое значение поля") from error
    except psycopg.OperationalError as error:
        raise DatabaseUnavailable("База данных недоступна") from error


def query(sql: str, params: QueryParams = ()) -> list[Row]:
    """Выполняет параметризованный запрос и возвращает все строки результата."""
    with transaction() as db:
        return db.execute(sql, params or None).fetchall()


def one(sql: str, params: QueryParams, *, db: DatabaseConnection | None = None) -> Row:
    """Возвращает первую строку или вызывает NotFound, используя переданную или новую транзакцию."""
    if db is None:
        with transaction() as connection:
            return one(sql, params, db=connection)
    row = db.execute(sql, params).fetchone()
    if row is None:
        raise NotFound("Запись не найдена")
    return row
