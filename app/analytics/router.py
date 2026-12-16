from fastapi import APIRouter

from ..core.types import Row
from . import repository

router = APIRouter(tags=["Отчёты"])


@router.get("/reports/{name}")
def report(name: repository.ReportName) -> list[Row]:
    """Возвращает отчёт по долгам, выручке, автопарку или каналам бронирования. Сводка выручки обновляется командой make refresh."""
    return repository.report(name)
