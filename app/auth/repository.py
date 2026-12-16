from ..core.database import direction, one, query, transaction
from ..core.pagination import Page
from ..core.types import Row
from .schemas import Employee


def credentials(username: str) -> Row | None:
    """Находит данные для проверки пароля и выпуска токена по логину."""
    rows = query(
        "SELECT id, password_hash, version, active FROM accounts WHERE username = %s",
        (username,),
    )
    return rows[0] if rows else None


def identity(uid: int, version: int) -> Row | None:
    """Выбирает профиль активного пользователя при совпадении версии доступа."""
    rows = query(
        """
        SELECT a.id, a.username, a.role, a.employee_id, e.branch_id
        FROM accounts a
        LEFT JOIN employees e ON e.id = a.employee_id
        WHERE a.id = %s AND a.active AND a.version = %s
        """,
        (uid, version),
    )
    return rows[0] if rows else None


def create(username: str, hashed: str, role: str, employee_id: int) -> Row:
    """Сохраняет хеш пароля и возвращает общедоступные поля новой учётной записи."""
    return one(
        """
        INSERT INTO accounts (username, password_hash, role, employee_id)
        VALUES (%s, %s, %s, %s)
        RETURNING id, username, role, employee_id, active
        """,
        (username, hashed, role, employee_id),
    )


def bootstrap(hashed: str) -> bool:
    """Создаёт первого администратора под блокировкой, исключающей параллельную инициализацию."""
    with transaction() as db:
        db.execute("SELECT pg_advisory_xact_lock(583917)")
        if db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            return False
        db.execute(
            """
            INSERT INTO accounts (username, password_hash, role)
            VALUES ('admin', %s, 'admin')
            """,
            (hashed,),
        )
        return True


def accounts(page: Page) -> list[Row]:
    """Выбирает страницу учётных записей без хешей паролей."""
    return query(
        f"""
        SELECT id, username, role, employee_id, active
        FROM accounts
        WHERE username ILIKE %s
        ORDER BY id {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (f"%{page.search}%", page.limit, page.offset),
    )


def access(uid: int, active: bool) -> Row:
    """Обновляет состояние учётной записи и увеличивает версию доступа."""
    return one(
        """
        UPDATE accounts
        SET active = %s, version = version + 1
        WHERE id = %s
        RETURNING id, username, active
        """,
        (active, uid),
    )


def employee(data: Employee) -> Row:
    """Сохраняет сотрудника и возвращает его идентификатор, филиал, имя и должность."""
    return one(
        """
        INSERT INTO employees (branch_id, full_name, phone, position)
        VALUES (%s, %s, %s, %s)
        RETURNING id, branch_id, full_name, position
        """,
        (data.branch_id, data.full_name, data.phone, data.position),
    )


def audit(page: Page) -> list[Row]:
    """Соединяет журнал действий с логинами авторов и применяет параметры поиска."""
    return query(
        f"""
        SELECT l.*, a.username
        FROM account_actions l
        JOIN accounts a ON a.id = l.actor_id
        WHERE concat_ws(' ', a.username, l.entity, l.operation) ILIKE %s
        ORDER BY l.id {direction(page.order)}
        LIMIT %s OFFSET %s
        """,
        (f"%{page.search}%", page.limit, page.offset),
    )
