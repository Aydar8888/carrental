"""Проверка паролей, определение пользователя и его роли."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.engine import Connection, RowMapping

from .db import Db, execute, problem, scalar_id
from .models import IdResult, Login, Registration, Token

router = APIRouter(prefix="/auth", tags=["Authentication"])
bearer = HTTPBearer(auto_error=False)
passwords = PasswordHash.recommended()
ISSUER = "carrental-api"
TTL = timedelta(hours=1)
Role = Literal["customer", "manager", "admin"]


@dataclass(frozen=True)
class Actor:
    username: str
    role: Role
    customer_id: int | None
    employee_id: int | None
    branch_id: int | None


def actor_from(account: RowMapping) -> Actor:
    return Actor(
        username=account["username"],
        role=account["role"],
        customer_id=account["customer_id"],
        employee_id=account["employee_id"],
        branch_id=account["branch_id"],
    )


def get_account(db: Connection, username: str) -> RowMapping | None:
    return (
        execute(db, "SELECT * FROM api_security.get_account(:username)", username=username)
        .mappings()
        .one_or_none()
    )


def identity(
    request: Request,
    db: Db,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Actor:
    if credentials is None:
        raise problem(401, "authentication_required")
    try:
        claims = jwt.decode(
            credentials.credentials,
            request.app.state.jwt_secret,
            algorithms=["HS256"],
            issuer=ISSUER,
            options={"require": ["sub", "iat", "exp", "iss", "ver"]},
        )
    except jwt.InvalidTokenError:
        raise problem(401, "invalid_token") from None
    account = get_account(db, claims["sub"])
    if (
        account is None
        or type(claims["ver"]) is not int
        or claims["ver"] != account["token_version"]
    ):
        raise problem(401, "invalid_token")
    return actor_from(account)


Identity = Annotated[Actor, Depends(identity)]


def require_roles(*roles: Role) -> Callable[[Actor], Actor]:
    def require(actor: Identity) -> Actor:
        if actor.role not in roles:
            raise problem(403, "forbidden")
        return actor

    return require


Admin = Annotated[Actor, Depends(require_roles("admin"))]
Staff = Annotated[Actor, Depends(require_roles("manager", "admin"))]
Customer = Annotated[Actor, Depends(require_roles("customer"))]


@router.post("/register", status_code=201, response_model=IdResult)
def register(body: Registration, db: Db) -> dict[str, int]:
    hashed = passwords.hash(body.password.get_secret_value())
    return scalar_id(
        db,
        "SELECT api_security.register_customer(:username,:hashed,:name,:email,:phone)",
        username=body.username,
        hashed=hashed,
        name=body.full_name,
        email=body.email.lower(),
        phone=body.phone,
    )


@router.post("/token", response_model=Token)
def login(body: Login, db: Db, request: Request, response: Response) -> Token:
    account = get_account(db, body.username)
    hashed = account["password_hash"] if account is not None else request.app.state.dummy_password
    valid = passwords.verify(body.password.get_secret_value(), hashed)
    if account is None or not valid:
        raise problem(401, "invalid_credentials")
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": account["username"],
            "iss": ISSUER,
            "iat": now,
            "exp": now + TTL,
            "ver": account["token_version"],
        },
        request.app.state.jwt_secret,
        algorithm="HS256",
    )
    response.headers["Cache-Control"] = "no-store"
    return Token(access_token=token, expires_in=int(TTL.total_seconds()))


@router.get("/me", response_model=Actor)
def me(actor: Identity) -> Actor:
    return actor
