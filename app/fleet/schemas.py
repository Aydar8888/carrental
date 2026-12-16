from datetime import date
from decimal import Decimal
from typing import Self

from pydantic import Field, PositiveInt, model_validator

from ..core.schemas import Record


class CarDetails(Record):
    brand: str = Field(min_length=1, max_length=50)
    model: str = Field(min_length=1, max_length=100)
    plate_number: str = Field(min_length=1, max_length=20)
    production_year: int = Field(ge=1886, le=date.today().year + 1)


class Car(CarDetails):
    branch_id: PositiveInt
    category_id: PositiveInt
    mileage: int = Field(ge=0)


class Maintenance(Record):
    car_id: PositiveInt
    start_date: date
    end_date: date
    description: str = Field(min_length=1)
    cost: Decimal = Field(ge=0, max_digits=10, decimal_places=2)

    @model_validator(mode="after")
    def dates(self) -> Self:
        """Проверяет, что обслуживание заканчивается после даты начала."""
        if self.end_date <= self.start_date:
            raise ValueError("Проверьте даты обслуживания")
        return self
