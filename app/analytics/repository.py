from typing import Literal

from ..core.database import load_sql, query
from ..core.types import Row

ReportName = Literal["debts", "monthly", "fleet", "channels"]

REPORTS: dict[ReportName, str] = {
    "debts": "05_debts.sql",
    "monthly": "07_monthly.sql",
    "fleet": "08_fleet.sql",
    "channels": "09_channels.sql",
}


def report(name: ReportName) -> list[Row]:
    """Загружает и выполняет запрос из списка доступных отчётов."""
    return query(load_sql(REPORTS[name]))
