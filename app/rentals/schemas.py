from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, PositiveInt

from ..core.schemas import Record


class Inspection(Record):
    employee_id: PositiveInt
    mileage: int = Field(ge=0)
    description: str | None = None


class ReturnInspection(Inspection):
    damage_fee: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)


class Payment(Record):
    amount: Decimal = Field(gt=0, decimal_places=2)
    method: Literal["cash", "card"]


class Pickup(Inspection):
    deposit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=10, decimal_places=2)


class Extension(Record):
    expected_end: date
    new_end: date
