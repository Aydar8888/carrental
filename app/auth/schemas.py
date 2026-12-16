from typing import Literal

from pydantic import BaseModel, Field, PositiveInt, SecretStr


class Employee(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str = Field(pattern=r"^\+?[0-9]{7,19}$")
    position: str = Field(min_length=1, max_length=100)
    branch_id: PositiveInt


class Account(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_.-]{3,64}$")
    password: SecretStr = Field(min_length=12, max_length=128)
    employee_id: PositiveInt
    role: Literal["manager", "mechanic", "analyst", "admin"]


class Access(BaseModel):
    active: bool
