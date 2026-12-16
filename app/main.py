from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from .analytics import router as analytics
from .auth.dependencies import authorize
from .auth.router import router as auth_router
from .bookings import router as bookings
from .core.exceptions import (
    ApplicationError,
    Conflict,
    DatabaseUnavailable,
    Forbidden,
    InvalidInput,
    NotFound,
)
from .customers import router as customers
from .fleet import router as fleet
from .rentals import router as rentals

app = FastAPI(title="Аренда автомобилей")
app.include_router(customers.router, dependencies=[Depends(authorize)], tags=["Клиенты"])
app.include_router(fleet.router, dependencies=[Depends(authorize)], tags=["Автопарк и ТО"])
app.include_router(bookings.router, dependencies=[Depends(authorize)], tags=["Бронирование"])
app.include_router(rentals.router, dependencies=[Depends(authorize)], tags=["Аренда и расчёты"])
app.include_router(analytics.router, dependencies=[Depends(authorize)])
app.include_router(auth_router)


@app.exception_handler(ApplicationError)
async def application_error(request: Request, error: Exception) -> JSONResponse:
    """Преобразует ошибку приложения в HTTP-ответ с кодом и описанием."""
    codes: dict[type[Exception], int] = {
        Forbidden: 403,
        InvalidInput: 422,
        Conflict: 409,
        NotFound: 404,
        DatabaseUnavailable: 503,
    }
    return JSONResponse(status_code=codes.get(type(error), 500), content={"detail": str(error)})
