"""Подключение к PostgreSQL и формирование ответов API."""

import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Connection, CursorResult, Engine
from sqlalchemy.exc import ArgumentError

from .models import Filters, Page

RowData = dict[str, Any]


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    jwt_secret: str = field(repr=False)

    @classmethod
    def from_environment(cls) -> Settings:
        return cls(os.environ.get("DATABASE_URL", ""), os.environ.get("CARRENTAL_JWT_SECRET", ""))

    def engine(self) -> Engine:
        if len(self.jwt_secret.encode("utf-8")) < 32:
            raise RuntimeError(
                "Set CARRENTAL_JWT_SECRET to a generated secret of at least 32 bytes."
            )
        try:
            url = make_url(self.database_url)
        except ArgumentError:
            raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection URL.") from None
        if url.drivername not in {"postgresql", "postgresql+psycopg"}:
            raise RuntimeError("DATABASE_URL must use PostgreSQL with psycopg.")
        return create_engine(url.set(drivername="postgresql+psycopg"), pool_pre_ping=True)


def get_connection(request: Request) -> Iterator[Connection]:
    with request.app.state.engine.begin() as connection:
        yield connection


Db = Annotated[Connection, Depends(get_connection, scope="function")]


def problem(status: int, code: str) -> HTTPException:
    headers = {"WWW-Authenticate": "Bearer"} if status == 401 else None
    return HTTPException(status_code=status, detail={"code": code}, headers=headers)


def execute(connection: Connection, statement: str, **params: object) -> CursorResult[Any]:
    return connection.execute(text(statement), params)


def scalar_id(connection: Connection, statement: str, **params: object) -> dict[str, int]:
    return {"id": execute(connection, statement, **params).scalar_one()}


def data(value: Any) -> Any:
    return jsonable_encoder(value, custom_encoder={Decimal: str})


def one(connection: Connection, statement: str, **params: object) -> RowData:
    row = execute(connection, statement, **params).mappings().one_or_none()
    if row is None:
        raise problem(404, "not_found")
    return data(dict(row))


def rows(connection: Connection, statement: str, **params: object) -> list[RowData]:
    return data([dict(row) for row in execute(connection, statement, **params).mappings()])


def page(
    connection: Connection, statement: str, order: str, filters: Filters, **params: object
) -> Page:
    result = rows(
        connection,
        f"{statement} ORDER BY {order} LIMIT :fetch_limit OFFSET :page_offset",
        fetch_limit=filters.limit + 1,
        page_offset=filters.offset,
        **params,
    )
    return Page(
        items=result[: filters.limit],
        limit=filters.limit,
        offset=filters.offset,
        has_more=len(result) > filters.limit,
    )
