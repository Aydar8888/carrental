"""Модели HTTP-запросов и проверка денежных сумм с точностью до копейки."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    model_validator,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
ShortCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Username = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9][a-z0-9._-]{2,63}$")
]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Id = Annotated[int, Field(gt=0, le=9223372036854775807)]
Mileage = Annotated[int, Field(ge=0, le=2147483647)]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Vin = Annotated[str, StringConstraints(pattern=r"^[A-HJ-NPR-Z0-9]{17}$")]
Plate = Annotated[str, StringConstraints(pattern=r"^[A-ZА-Я0-9-]{3,20}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Changes(Input):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def require_fields(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("supply at least one field to update")
        if any(
            getattr(self, field) is None for field in self.model_fields_set - self.nullable_fields
        ):
            raise ValueError("only nullable fields can be cleared")
        return self


class IdResult(BaseModel):
    id: int


class Page(BaseModel):
    items: list[dict[str, Any]]
    limit: int
    offset: int
    has_more: bool


class Filters(Input):
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, le=2147483647)


class SearchFilters(Filters):
    q: str | None = Field(None, min_length=1, max_length=100)


class Login(Input):
    username: Username
    password: SecretStr = Field(min_length=1, max_length=128)


class Registration(Login):
    password: SecretStr = Field(min_length=12, max_length=128)
    full_name: Name
    email: EmailStr
    phone: Phone | None = None


class Token(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class CustomerChanges(Changes):
    nullable_fields = frozenset({"phone"})
    full_name: Name | None = None
    email: EmailStr | None = None
    phone: Phone | None = None


class LicenseInput(Input):
    issuing_country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    license_number: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{3,32}$")]
    issued_on: date
    expires_on: date


class CarInput(Input):
    branch_id: Id
    category_id: Id
    vin: Vin
    plate_number: Plate
    make: Name
    model: Name
    mileage_km: Mileage
    commissioned_on: date


class CarChanges(Changes):
    branch_id: Id | None = None
    category_id: Id | None = None
    plate_number: Plate | None = None
    make: Name | None = None
    model: Name | None = None
    status: Literal["active", "retired"] | None = None


class CarFilters(SearchFilters):
    branch_id: Id | None = None
    category_id: Id | None = None
    status: Literal["active", "retired"] | None = None
    sort: Literal["id", "-id", "make", "mileage", "-mileage"] = "id"


class BookingWindow(Input):
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class AvailableFilters(BookingWindow):
    branch_id: Id | None = None
    category_id: Id | None = None


class BranchInput(Input):
    code: ShortCode
    name: Name
    city: Name
    address: Name
    time_zone: Name


class BranchChanges(Changes):
    name: Name | None = None
    city: Name | None = None
    address: Name | None = None
    time_zone: Name | None = None
    is_active: bool | None = None


class TariffInput(Input):
    category_id: Id
    code: ShortCode
    name: Name
    daily_rate: PositiveMoney
    deposit_amount: Money = Decimal(0)
    late_daily_rate: Money = Decimal(0)


class TariffChanges(Changes):
    name: Name | None = None
    daily_rate: PositiveMoney | None = None
    deposit_amount: Money | None = None
    late_daily_rate: Money | None = None
    is_active: bool | None = None


class TariffFilters(SearchFilters):
    category_id: Id | None = None
    is_active: bool | None = None


class BookingInput(BookingWindow):
    car_id: Id
    tariff_id: Id
    service_ids: list[Id] = Field(default_factory=list, max_length=50)


class BookingFilters(Filters):
    status: Literal["confirmed", "cancelled", "expired", "fulfilled"] | None = None
    branch_id: Id | None = None
    sort: Literal["-starts_at", "starts_at", "-id"] = "-starts_at"


class ExtendInput(Input):
    ends_at: AwareDatetime


class IssueInput(Input):
    driver_license_id: Id
    mileage_km: Mileage
    notes: Notes | None = None


class RentalFilters(Filters):
    branch_id: Id | None = None
    state: Literal["on_rent", "awaiting_settlement", "closed"] | None = None
    sort: Literal["-issued_at", "issued_at", "-id"] = "-issued_at"


class ReturnInput(Input):
    mileage_km: Mileage
    notes: Notes | None = None
    damage_amount: Money = Decimal(0)


class PaymentInput(Input):
    kind: Literal["rental_payment", "rental_refund", "deposit_refund"]
    amount: PositiveMoney
    operation_key: UUID
    original_payment_id: Id | None = None


class MaintenanceInput(Input):
    car_id: Id
    kind: Literal["scheduled_service", "repair"]
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    notes: Notes | None = None


class MaintenanceAction(Input):
    action: Literal["start", "complete", "cancel"]
    mileage_km: Mileage | None = None
    cost: Money | None = None

    @model_validator(mode="after")
    def check_completion(self) -> Self:
        if self.action == "complete" and (self.mileage_km is None or self.cost is None):
            raise ValueError("completion requires mileage_km and cost")
        if self.action != "complete" and (self.mileage_km is not None or self.cost is not None):
            raise ValueError("mileage_km and cost are used for completion")
        return self


class MaintenanceFilters(Filters):
    car_id: Id | None = None
    status: Literal["planned", "in_progress", "completed", "cancelled"] | None = None


class ReportFilters(AvailableFilters):
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    date_from: date | None = None
    date_to: date | None = None
    as_of: AwareDatetime | None = None
    as_of_date: date | None = None
    customer_id: Id | None = None
    limit: int = Field(20, ge=1, le=100)
    offset: int = Field(0, ge=0, le=2147483647)
