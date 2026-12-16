import os
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ..core.exceptions import Forbidden
from ..core.types import Row
from . import repository
from .schemas import Account

TOKEN_TTL_SECONDS = 30 * 60
hasher = PasswordHasher()
DUMMY = hasher.hash(os.urandom(32))


def secret() -> str:
    """Читает ключ подписи токенов и проверяет его минимальную длину."""
    value = os.environ.get("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET не задан. Выполните make env")
    return value


def login(username: str, password: str) -> str | None:
    """Проверяет пароль и выдаёт активному пользователю подписанный токен."""
    account = repository.credentials(username)
    try:
        hasher.verify(account["password_hash"] if account else DUMMY, password)
    except (VerificationError, InvalidHashError):
        return None
    if not account or not account["active"]:
        return None
    now = int(time.time())
    payload = {
        "sub": str(account["id"]),
        "ver": account["version"],
        "iat": now,
        "exp": now + TOKEN_TTL_SECONDS,
    }
    return jwt.encode(payload, secret(), algorithm="HS256")


def authenticate(token: str) -> Row | None:
    """Проверяет подпись, срок действия и версию токена перед загрузкой профиля."""
    try:
        data = jwt.decode(
            token,
            secret(),
            algorithms=["HS256"],
            options={"require": ["sub", "ver", "exp", "iat"]},
        )
        return repository.identity(int(data["sub"]), data["ver"])
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None


def create(data: Account) -> Row:
    """Хеширует пароль и сохраняет учётную запись сотрудника."""
    return repository.create(
        data.username,
        hasher.hash(data.password.get_secret_value()),
        data.role,
        data.employee_id,
    )


def access(uid: int, active: bool, actor: Row) -> Row:
    """Меняет состояние доступа, запрещая пользователю менять собственную учётную запись."""
    if uid == actor["id"]:
        raise Forbidden("Нельзя менять доступ собственной учётной записи")
    return repository.access(uid, active)


def allowed(role: str, resource: str, method: str) -> bool:
    """Определяет, разрешено ли роли выполнить указанный метод для ресурса."""
    if role == "admin":
        return True
    if resource == "reports":
        return role == "analyst"
    if resource in {"cars", "categories", "branches", "maintenance"}:
        return role == "mechanic" or (role == "manager" and method == "GET")
    if resource in {"services", "tariffs"}:
        return role == "manager" and method == "GET"
    return role == "manager" and resource in {
        "customers",
        "driver-licenses",
        "registrations",
        "bookings",
        "rentals",
    }
