"""Запуск миграций CarRental в PostgreSQL."""

from os import environ

from alembic import context
from sqlalchemy import create_engine, make_url
from sqlalchemy.pool import NullPool


def run_migrations_offline() -> None:
    context.configure(dialect_name="postgresql", literal_binds=True)

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    database_url = environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection URL.")

    url = make_url(database_url)
    if url.drivername == "postgresql":
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise RuntimeError("DATABASE_URL must use postgresql or postgresql+psycopg.")

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
