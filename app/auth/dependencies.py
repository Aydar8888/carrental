from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from starlette.concurrency import run_in_threadpool

from ..core.actor import actor_id
from ..core.exceptions import Forbidden
from ..core.types import Row
from . import service

bearer = OAuth2PasswordBearer(tokenUrl="/auth/token")


def unauthorized() -> HTTPException:
    """Создаёт ответ об отказе во входе с указанием схемы Bearer."""
    return HTTPException(
        401,
        "Требуется действующая учётная запись",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def current_user(token: str = Depends(bearer)) -> AsyncIterator[Row]:
    """Проверяет токен и связывает действия в рамках запроса с пользователем."""
    user = await run_in_threadpool(service.authenticate, token)
    if not user:
        raise unauthorized()
    reset = actor_id.set(user["id"])
    try:
        yield user
    finally:
        actor_id.reset(reset)


CurrentUser = Annotated[Row, Depends(current_user)]


def authorize(request: Request, user: CurrentUser) -> Row:
    """Проверяет доступ роли к ресурсу и HTTP-методу текущего маршрута."""
    resource = request.scope["route"].path.split("/")[1]
    if not service.allowed(user["role"], resource, request.method):
        raise Forbidden("Недостаточно прав")
    return user
