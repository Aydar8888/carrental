import os
from typing import TypedDict

from dotenv import load_dotenv

load_dotenv()


class DatabaseSettings(TypedDict):
    host: str
    port: str
    dbname: str
    user: str
    password: str


def database_settings() -> DatabaseSettings:
    """Читает параметры подключения для роли rental_app из окружения."""
    return {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": os.getenv("DB_PORT", "5433"),
        "dbname": os.getenv("DB_NAME", "car_rental"),
        "user": "rental_app",
        "password": os.environ["APP_PASSWORD"],
    }
