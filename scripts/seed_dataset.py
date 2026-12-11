"""Воспроизводимая генерация демонстрационных данных CarRental."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from random import Random
from uuid import NAMESPACE_URL, UUID, uuid5

from faker import Faker

SeedValue = int | str | date | Decimal | UUID | None
SeedRow = tuple[SeedValue, ...]
SeedBatch = dict[str, list[SeedRow]]


@dataclass(frozen=True)
class Profile:
    bookings: int
    cars: int
    customers: int


PROFILES = {
    "demo": Profile(bookings=480, cars=24, customers=120),
    "load": Profile(bookings=100_000, cars=600, customers=18_000),
}

BRANCHES = (
    ("MSK", "Москва", "Europe/Moscow"),
    ("SPB", "Санкт-Петербург", "Europe/Moscow"),
    ("KZN", "Казань", "Europe/Moscow"),
    ("EKB", "Екатеринбург", "Asia/Yekaterinburg"),
    ("NSK", "Новосибирск", "Asia/Novosibirsk"),
    ("VVO", "Владивосток", "Asia/Vladivostok"),
)
CATEGORIES = (
    ("economy", "Эконом", 2200, "Lada", "Vesta"),
    ("comfort", "Комфорт", 3200, "Hyundai", "Solaris"),
    ("business", "Бизнес", 5200, "Toyota", "Camry"),
    ("suv", "Внедорожник", 4700, "Haval", "Jolion"),
)
SERVICES = (
    ("child_seat", "Детское кресло", 300),
    ("insurance", "Страховка", 700),
    ("extra_driver", "Дополнительный водитель", 500),
)

DIMENSION_COLUMNS = {
    "branches": ("id", "code", "name", "city", "address", "time_zone"),
    "car_categories": ("id", "code", "name", "service_interval_km", "service_interval_days"),
    "employees": ("id", "branch_id", "full_name", "email", "role"),
    "customers": ("id", "full_name", "email", "created_at"),
    "driver_licenses": (
        "id",
        "customer_id",
        "issuing_country",
        "license_number",
        "issued_on",
        "expires_on",
        "revoked_at",
    ),
    "cars": (
        "id",
        "branch_id",
        "category_id",
        "vin",
        "plate_number",
        "make",
        "model",
        "mileage_km",
        "commissioned_on",
        "commissioned_mileage_km",
    ),
    "tariffs": (
        "id",
        "category_id",
        "code",
        "name",
        "daily_rate",
        "deposit_amount",
        "late_daily_rate",
    ),
    "services": ("id", "code", "name", "daily_rate"),
}
HISTORY_COLUMNS = {
    "bookings": (
        "id",
        "customer_id",
        "car_id",
        "branch_id",
        "tariff_id",
        "starts_at",
        "ends_at",
        "status",
        "daily_rate",
        "deposit_amount",
        "late_daily_rate",
        "discount_pct",
        "created_at",
    ),
    "booking_services": ("booking_id", "service_id", "daily_rate"),
    "rentals": (
        "id",
        "booking_id",
        "car_id",
        "driver_license_id",
        "issued_at",
        "returned_at",
        "closed_at",
    ),
    "inspections": (
        "id",
        "rental_id",
        "employee_id",
        "kind",
        "inspected_at",
        "mileage_km",
        "condition_notes",
    ),
    "rental_charges": ("id", "rental_id", "kind", "amount", "created_at", "note"),
    "payments": (
        "id",
        "rental_id",
        "employee_id",
        "kind",
        "amount",
        "posted_at",
        "operation_key",
        "original_payment_id",
    ),
    "maintenance": (
        "id",
        "car_id",
        "kind",
        "status",
        "starts_at",
        "ends_at",
        "started_at",
        "completed_at",
        "completed_mileage_km",
        "cost_amount",
        "note",
    ),
}
COLUMNS = DIMENSION_COLUMNS | HISTORY_COLUMNS


@dataclass
class Car:
    id: int
    branch: int
    category: int
    mileage: int

    @property
    def manager(self) -> int:
        return 3 * (self.branch - 1) + 1


def discount(total: int, percent: int) -> Decimal:
    return (Decimal(total) * percent / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Dataset:
    def __init__(self, profile: Profile, booking_count: int, seed: int, as_of: date) -> None:
        self.profile = profile
        self.booking_count = booking_count
        self.seed = seed
        self.anchor = datetime(as_of.year, as_of.month, as_of.day, 9, tzinfo=UTC)
        rounds = (booking_count + profile.cars - 1) // profile.cars
        self.first_slot = self.anchor - timedelta(days=8 * (rounds - 1) + 1)
        self.rng = Random(seed)
        self.fake = Faker("ru_RU")
        self.fake.seed_instance(seed)
        self.ids = Counter()
        self.cars = [
            Car(
                car_id,
                self.rng.choices(range(1, len(BRANCHES) + 1), weights=(32, 22, 16, 12, 10, 8))[0],
                self.rng.choices(range(1, len(CATEGORIES) + 1), weights=(45, 30, 10, 15))[0],
                self.rng.randrange(500, 45_000),
            )
            for car_id in range(1, profile.cars + 1)
        ]

    def dimensions(self) -> Iterator[tuple[str, Iterator[SeedRow]]]:
        yield (
            "branches",
            (
                (i, code, f"Пункт проката {code}", city, f"Учебный проезд, {i}", zone)
                for i, (code, city, zone) in enumerate(BRANCHES, 1)
            ),
        )
        yield (
            "car_categories",
            (
                (i, code, name, 12_000 if code == "suv" else 15_000, 365)
                for i, (code, name, _, _, _) in enumerate(CATEGORIES, 1)
            ),
        )
        yield (
            "employees",
            (
                (
                    3 * (branch - 1) + slot,
                    branch,
                    self.fake.name(),
                    f"employee-{branch}-{slot}@example.test",
                    "admin" if slot == 3 else "manager",
                )
                for branch in range(1, len(BRANCHES) + 1)
                for slot in range(1, 4)
            ),
        )
        yield (
            "customers",
            (
                (
                    i,
                    self.fake.name(),
                    f"customer-{i:07d}@example.test",
                    self.first_slot - timedelta(days=self.rng.randrange(35, 800)),
                )
                for i in range(1, self.profile.customers + 1)
            ),
        )
        yield "driver_licenses", self.licenses()
        yield (
            "cars",
            (
                (
                    car.id,
                    car.branch,
                    car.category,
                    f"XTA{car.id:014d}",
                    f"TEST{car.id:06d}",
                    CATEGORIES[car.category - 1][3],
                    CATEGORIES[car.category - 1][4],
                    car.mileage,
                    (self.first_slot - timedelta(days=150)).date(),
                    car.mileage,
                )
                for car in self.cars
            ),
        )
        yield (
            "tariffs",
            (
                (i, i, "daily", f"Посуточный · {name}", rate, 2000 * i, 350 * i)
                for i, (_, name, rate, _, _) in enumerate(CATEGORIES, 1)
            ),
        )
        yield (
            "services",
            ((i, code, name, rate) for i, (code, name, rate) in enumerate(SERVICES, 1)),
        )

    def licenses(self) -> Iterator[SeedRow]:
        earliest = (self.first_slot - timedelta(days=900)).date()
        expiry = (self.anchor + timedelta(days=1200)).date()
        for i in range(1, self.profile.customers + 1):
            yield i, i, "RU", f"TEST{i:08d}", earliest, expiry, None
        yield (
            self.profile.customers + 1,
            1,
            "RU",
            "TESTEXPIRED",
            earliest,
            self.anchor.date() - timedelta(days=10),
            None,
        )
        yield (
            self.profile.customers + 2,
            2,
            "RU",
            "TESTREVOKED",
            earliest,
            expiry,
            self.anchor - timedelta(days=5),
        )

    def add(self, batch: SeedBatch, table: str, *columns: SeedValue) -> int:
        self.ids[table] += 1
        row_id = self.ids[table]
        batch[table].append((row_id, *columns))
        return row_id

    def history(self, batch_size: int) -> Iterator[SeedBatch]:
        for first in range(1, self.booking_count + 1, batch_size):
            batch = {table: [] for table in HISTORY_COLUMNS}
            for booking_id in range(first, min(first + batch_size, self.booking_count + 1)):
                self.add_booking(batch, booking_id)
            yield batch

    def plan(self, booking_id: int, car: Car) -> tuple[bool, str, datetime, datetime, int]:
        cycle = (booking_id - 1) // self.profile.cars
        latest = booking_id + self.profile.cars > self.booking_count
        if latest:
            state = (
                "active",
                "overdue",
                "confirmed",
                "confirmed",
                "confirmed",
                "confirmed",
                "cancelled",
                "expired",
                "closed",
                "unpaid",
            )[car.id % 10]
            start_day, days = {
                "active": (-1, 3),
                "overdue": (-2, 1),
                "confirmed": (2, 3),
                "cancelled": (1, 2),
                "expired": (-3, 1),
                "closed": (-3, 1),
                "unpaid": (-3, 1),
            }[state]
            start = self.anchor + timedelta(days=start_day, hours=car.id % 5)
        else:
            state = self.rng.choices(
                ("closed", "unpaid", "cancelled", "expired"),
                weights=(82, 4, 10, 4),
            )[0]
            start = self.first_slot + timedelta(days=8 * cycle, hours=self.rng.randrange(8))
            days = self.rng.choices((1, 2, 3, 4), weights=(38, 34, 18, 10))[0]
        return latest, state, start, start + timedelta(days=days), days

    def add_booking(self, batch: SeedBatch, booking_id: int) -> None:
        car = self.cars[(booking_id - 1) % self.profile.cars]
        latest, state, start, end, days = self.plan(booking_id, car)
        customer = self.rng.randint(1, self.profile.customers)
        if self.rng.random() < 0.60:
            customer = self.rng.randint(1, max(2, self.profile.customers // 5))
        status = state if state in {"confirmed", "cancelled", "expired"} else "fulfilled"
        historical_rebate = 200 if start < self.anchor - timedelta(days=365) else 0
        rate = CATEGORIES[car.category - 1][2] - historical_rebate
        deposit = 2000 * car.category
        late_rate = 350 * car.category
        percent = self.rng.choices((0, 5, 10, 15), weights=(64, 16, 16, 4))[0]
        created_at = min(
            start - timedelta(days=self.rng.randrange(1, 31)), self.anchor - timedelta(hours=1)
        )
        batch["bookings"].append(
            (
                booking_id,
                customer,
                car.id,
                car.branch,
                car.category,
                start,
                end,
                status,
                rate,
                deposit,
                late_rate,
                percent,
                created_at,
            )
        )

        service_daily = 0
        for service_id, (_, _, service_rate) in enumerate(SERVICES, 1):
            if self.rng.random() < (0.29, 0.46, 0.12)[service_id - 1]:
                agreed_rate = service_rate - historical_rebate // 4
                service_daily += agreed_rate
                batch["booking_services"].append((booking_id, service_id, agreed_rate))
        if status == "fulfilled":
            self.add_rental(
                batch,
                booking_id,
                car,
                customer,
                state,
                start,
                end,
                days * rate,
                days * service_daily,
                percent,
                deposit,
                late_rate,
            )
        self.add_maintenance(batch, car, latest, state, start)

    def add_rental(
        self,
        batch: SeedBatch,
        booking_id: int,
        car: Car,
        customer: int,
        state: str,
        start: datetime,
        end: datetime,
        base: int,
        services: int,
        percent: int,
        deposit: int,
        late_rate: int,
    ) -> None:
        issued_at = start + timedelta(minutes=self.rng.randrange(0, 90))
        returned_at = None
        if state in {"closed", "unpaid"}:
            returned_at = end + timedelta(
                hours=self.rng.choices((-4, 0, 2, 6), weights=(14, 62, 15, 9))[0]
            )
        closed_at = (
            returned_at + timedelta(hours=2)
            if state == "closed" and returned_at is not None
            else None
        )
        rental_id = self.add(
            batch, "rentals", booking_id, car.id, customer, issued_at, returned_at, closed_at
        )
        self.add(
            batch, "inspections", rental_id, car.manager, "pickup", issued_at, car.mileage, None
        )
        rebate = discount(base + services, percent)
        total = base + services - rebate
        for kind, amount in (("base", base), ("services", services), ("discount", rebate)):
            if amount:
                self.add(batch, "rental_charges", rental_id, kind, amount, issued_at, None)
        deposit_id = self.add_payment(
            batch, rental_id, car.manager, "deposit_received", deposit, issued_at
        )
        if returned_at is None:
            return

        car.mileage += self.rng.randint(35, 650)
        self.add(
            batch, "inspections", rental_id, car.manager, "return", returned_at, car.mileage, None
        )
        if returned_at > end:
            self.add(batch, "rental_charges", rental_id, "late_fee", late_rate, returned_at, None)
            total += late_rate
        if self.rng.random() < 0.12:
            damage = self.rng.choice((450, 800, 1250))
            self.add(
                batch,
                "rental_charges",
                rental_id,
                "damage",
                damage,
                returned_at,
                "Учебный пример повреждения",
            )
            total += damage

        paid_at = returned_at + timedelta(minutes=15)
        if state == "unpaid":
            self.add_payment(batch, rental_id, car.manager, "rental_payment", total // 2, paid_at)
            return

        overpayment = 150 if self.rng.random() < 0.08 else 0
        payment_id = self.add_payment(
            batch, rental_id, car.manager, "rental_payment", total + overpayment, paid_at
        )
        if overpayment:
            self.add_payment(
                batch,
                rental_id,
                car.manager,
                "rental_refund",
                overpayment,
                paid_at + timedelta(minutes=5),
                payment_id,
            )
        self.add_payment(
            batch,
            rental_id,
            car.manager,
            "deposit_refund",
            deposit,
            paid_at + timedelta(minutes=10),
            deposit_id,
        )

    def add_payment(
        self,
        batch: SeedBatch,
        rental: int,
        employee: int,
        kind: str,
        amount: Decimal | int,
        at: datetime,
        original: int | None = None,
    ) -> int:
        key = uuid5(NAMESPACE_URL, f"carrental-seed/{self.seed}/{self.ids['payments'] + 1}")
        return self.add(batch, "payments", rental, employee, kind, amount, at, key, original)

    def add_maintenance(
        self, batch: SeedBatch, car: Car, latest: bool, state: str, booking_start: datetime
    ) -> None:
        if not latest:
            if self.rng.random() >= 0.13:
                return
            planned_at = booking_start + timedelta(days=5)
            finished_at = planned_at + timedelta(hours=5)
            kind = self.rng.choice(("scheduled_service", "scheduled_service", "repair"))
            car.mileage += self.rng.randint(3, 45)
            self.add(
                batch,
                "maintenance",
                car.id,
                kind,
                "completed",
                planned_at,
                planned_at + timedelta(hours=8),
                planned_at,
                finished_at,
                car.mileage,
                self.rng.choice((1800, 2900, 5500, 9700)),
                None,
            )
        elif state == "confirmed" and car.id % 3 == 0:
            started_at = self.anchor - timedelta(hours=4)
            self.add(
                batch,
                "maintenance",
                car.id,
                "repair",
                "in_progress",
                started_at,
                self.anchor + timedelta(hours=8),
                started_at,
                None,
                None,
                None,
                "Текущий ремонт",
            )
        elif car.id % 3 == 1:
            start = self.anchor + timedelta(days=6)
            self.add(
                batch,
                "maintenance",
                car.id,
                "scheduled_service",
                "planned",
                start,
                start + timedelta(hours=6),
                None,
                None,
                None,
                None,
                None,
            )
        elif car.id % 5 == 2:
            start = self.anchor - timedelta(days=2)
            self.add(
                batch,
                "maintenance",
                car.id,
                "repair",
                "cancelled",
                start,
                start + timedelta(hours=6),
                None,
                None,
                None,
                None,
                None,
            )
