from datetime import date
from typing import Self

from pydantic import Field, PositiveInt, model_validator

from ..core.schemas import Record


class Customer(Record):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(pattern=r"^\+?[0-9]{7,19}$")
    email: str | None = Field(None, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LicenseData(Record):
    license_number: str = Field(min_length=1, max_length=30)
    issue_date: date
    expiry_date: date

    @model_validator(mode="after")
    def dates(self) -> Self:
        """Проверяет, что срок действия прав заканчивается после даты выдачи."""
        if self.expiry_date <= self.issue_date:
            raise ValueError("Проверьте срок действия прав")
        return self


class License(LicenseData):
    customer_id: PositiveInt


class Registration(Record):
    customer: Customer
    license: LicenseData
