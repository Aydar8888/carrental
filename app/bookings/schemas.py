from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field, PositiveInt

from ..core.schemas import Record


class Service(Record):
    name: str = Field(min_length=1, max_length=100)
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)


class Booking(Record):
    tariff: Literal["standard", "week", "month"] = "standard"
    customer_id: PositiveInt
    car_id: PositiveInt
    start_date: date
    end_date: date
    channel: Literal["office", "phone"] = "office"
    service_ids: list[PositiveInt] = Field(default_factory=list)


class Reschedule(Record):
    start_date: date
    end_date: date
    expected_start: date
    expected_end: date
