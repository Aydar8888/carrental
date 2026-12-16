from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import PositiveInt

from ..core.pagination import DescendingQuery, PageQuery
from ..core.types import Row
from . import repository, service
from .dependencies import CurrentUser, authorize, unauthorized
from .schemas import Access, Account, Employee

router = APIRouter(tags=["Доступ"])


@router.post("/auth/token")
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()]) -> Row:
    """Выдаёт токен по логину и паролю и указывает срок его действия в секундах."""
    value = service.login(form.username, form.password)
    if not value:
        raise unauthorized()
    return {
        "access_token": value,
        "token_type": "bearer",
        "expires_in": service.TOKEN_TTL_SECONDS,
    }


@router.get("/auth/me")
def me(user: CurrentUser) -> Row:
    """Возвращает профиль, роль и филиал текущего пользователя."""
    return user


admin = APIRouter(prefix="/admin", dependencies=[Depends(authorize)])


@admin.post("/employees", status_code=201)
def create_employee(data: Employee) -> Row:
    """Добавляет сотрудника в выбранный филиал."""
    return repository.employee(data)


@admin.post("/accounts", status_code=201)
def create_account(data: Account) -> Row:
    """Создаёт учётную запись для сотрудника и назначает ему роль."""
    return service.create(data)


@admin.get("/accounts")
def accounts(page: PageQuery) -> list[Row]:
    """Показывает учётные записи с поиском по логину."""
    return repository.accounts(page)


@admin.patch("/accounts/{uid}")
def change_access(uid: PositiveInt, data: Access, user: CurrentUser) -> Row:
    """Блокирует или активирует учётную запись и отзывает старые токены."""
    return service.access(uid, data.active, user)


@admin.get("/audit")
def audit(page: DescendingQuery) -> list[Row]:
    """Показывает действия сотрудников с поиском по логину, таблице и операции."""
    return repository.audit(page)


router.include_router(admin)
