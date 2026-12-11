"""Демонстрационный интерфейс CarRental на Streamlit."""

import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

import httpx2
import streamlit as st

API_URL = os.environ.get("CARRENTAL_API_URL", "http://127.0.0.1:8000/api/v1").rstrip("/")
MOSCOW = ZoneInfo("Europe/Moscow")
ROLES = {"customer": "Клиент", "manager": "Менеджер", "admin": "Администратор"}
STATES = {
    "confirmed": "Подтверждена",
    "cancelled": "Отменена",
    "expired": "Неявка",
    "fulfilled": "Авто выдано",
    "on_rent": "В аренде",
    "awaiting_settlement": "Ожидает расчёта",
    "closed": "Закрыт",
}
ERRORS = {
    "invalid_credentials": "Проверьте логин и пароль.",
    "invalid_request": "Проверьте поля формы.",
    "booking_period_conflict": "Автомобиль уже занят на выбранное время. Повторите поиск.",
    "actual_rental_period_conflict": "Фактические периоды аренды пересекаются. Обновите договор.",
    "booking_conflicts_with_maintenance": "На выбранное время запланировано обслуживание.",
    "invalid_availability_window": "Укажите будущий период с окончанием позже начала.",
    "invalid_booking_window": "Время начала прошло. Повторите поиск.",
    "booking_cannot_be_issued": "Время выдачи ещё не наступило, срок брони истёк или бронь уже использована.",
    "invalid_driver_license": "Выберите действующее удостоверение клиента.",
    "mileage_cannot_decrease": "Пробег при осмотре должен быть не меньше текущего.",
    "rental_balance_not_settled": "Сначала завершите оплату и возврат залога.",
    "payment_key_conflict": "Эта оплата уже обрабатывается. Обновите договор.",
    "car_unavailable": "Автомобиль сейчас недоступен для выдачи.",
    "duplicate_or_conflicting_record": "Такая запись уже существует или конфликтует с другой операцией.",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def api(
    path: str,
    *,
    body: Mapping[str, object] | None = None,
    params: Mapping[str, str | int | bool] | None = None,
    method: str | None = None,
) -> Any:
    token = st.session_state.get("token")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = httpx2.request(
            method or ("GET" if body is None else "POST"),
            f"{API_URL}{path}",
            headers=headers,
            params=params,
            json=body,
            timeout=10,
            trust_env=False,
        )
    except httpx2.HTTPError as error:
        raise ApiError(503, "Не удалось подключиться к CarRental API.") from error
    if response.status_code == 204:
        return None
    try:
        payload = response.json()
    except ValueError as error:
        raise ApiError(502, "CarRental API вернул неожиданный ответ.") from error
    if response.is_error:
        detail = payload.get("detail", {}) if isinstance(payload, dict) else {}
        code = detail.get("code") if isinstance(detail, dict) else None
        fallback = {
            401: "Войдите в систему.",
            403: "Для этой операции нужны другие права.",
            404: "Запись недоступна.",
        }
        raise ApiError(
            response.status_code,
            ERRORS.get(code, fallback.get(response.status_code, "Операция не выполнена.")),
        )
    return payload


def saved(message: str) -> None:
    st.session_state["notice"] = message
    st.rerun()


def money(value: str | int | Decimal) -> str:
    return f"{Decimal(value):,.2f} ₽".replace(",", " ").replace(".", ",")


def local(value: str | None) -> str:
    return (
        datetime.fromisoformat(value).astimezone(MOSCOW).strftime("%d.%m.%Y %H:%M")
        if value
        else "—"
    )


def show_rows(records: Sequence[Mapping[str, object]], columns: Mapping[str, str]) -> None:
    st.dataframe(
        [{label: row.get(field) for field, label in columns.items()} for row in records],
        hide_index=True,
        width="stretch",
    )


def sign_in() -> None:
    mode = st.radio(
        "Действие", ["Вход", "Регистрация"], horizontal=True, label_visibility="collapsed"
    )
    name = ""
    email = ""
    with st.form("login", clear_on_submit=True):
        username = st.text_input("Логин")
        password = st.text_input(
            "Пароль", type="password", help="Минимум 12 символов при регистрации."
        )
        if mode == "Регистрация":
            name = st.text_input("Имя и фамилия")
            email = st.text_input("Электронная почта")
        submit = st.form_submit_button(
            "Войти" if mode == "Вход" else "Зарегистрироваться", type="primary"
        )
    if submit:
        credentials = {"username": username.strip().lower(), "password": password}
        if mode == "Регистрация":
            api("/auth/register", body=credentials | {"full_name": name, "email": email})
        st.session_state["token"] = api("/auth/token", body=credentials)["access_token"]
        st.rerun()


def closest_window(hours: int) -> dict[str, str]:
    start = datetime.now(UTC) + timedelta(seconds=5)
    return {"starts_at": start.isoformat(), "ends_at": (start + timedelta(hours=hours)).isoformat()}


def search_cars() -> None:
    branches = {row["id"]: row["name"] for row in api("/branches", params={"limit": 100})["items"]}
    branch = st.selectbox(
        "Филиал", [None, *branches], format_func=lambda key: branches.get(key, "Все филиалы")
    )
    nearest = st.toggle("Ближайшая выдача", value=True)
    hours: int | None = None
    first: datetime | None = None
    last: datetime | None = None
    with st.form("search"):
        if nearest:
            hours = st.number_input("Продолжительность, часов", 1, 168, 24)
        else:
            start = (datetime.now(MOSCOW) + timedelta(hours=1)).replace(
                tzinfo=None, second=0, microsecond=0
            )
            first = st.datetime_input("Начало, МСК", value=start, required=True)
            last = st.datetime_input(
                "Окончание, МСК", value=start + timedelta(days=1), required=True
            )
        search = st.form_submit_button("Найти автомобили", type="primary")
    if search:
        st.session_state.pop("search_results", None)
        if hours is not None:
            window = closest_window(hours)
        else:
            if first is None or last is None:
                st.error("Укажите начало и окончание брони.")
                return
            window = {
                "starts_at": first.replace(tzinfo=MOSCOW).isoformat(),
                "ends_at": last.replace(tzinfo=MOSCOW).isoformat(),
            }
        filters: dict[str, str | int] = dict(window)
        if branch is not None:
            filters["branch_id"] = branch
        st.session_state["search_results"] = {
            "cars": api("/cars/available", params=filters),
            "window": window,
            "hours": hours,
        }


def book_car() -> None:
    st.subheader("Поиск автомобиля")
    search_cars()
    found = st.session_state.get("search_results")
    if not found:
        return
    cars = {row["car_id"]: row for row in found["cars"]}
    if not cars:
        st.info("На выбранный период свободных машин нет.")
        return
    if found["hours"] is None:
        st.caption(
            f"Результаты для периода {local(found['window']['starts_at'])} – {local(found['window']['ends_at'])} МСК"
        )
    else:
        st.caption(f"Ближайшая выдача · {found['hours']} ч · старт фиксируется при бронировании")
    selected = st.selectbox(
        "Автомобиль",
        list(cars),
        format_func=lambda key: " ".join(
            cars[key][field] for field in ("make", "model", "plate_number", "branch_name")
        ),
    )
    car = cars[selected]
    tariff_page = api(
        "/tariffs",
        params={
            "category_id": car["category_id"],
            "is_active": True,
            "limit": 100,
        },
    )
    tariffs = {row["id"]: row for row in tariff_page["items"]}
    if not tariffs:
        st.info("У выбранного автомобиля пока нет активного тарифа.")
        return
    services = {row["id"]: row for row in api("/services")}
    with st.form("booking"):
        tariff = st.selectbox(
            "Тариф",
            list(tariffs),
            format_func=lambda key: (
                f"{tariffs[key]['name']} · {money(tariffs[key]['daily_rate'])}/сут."
                f" · залог {money(tariffs[key]['deposit_amount'])}"
            ),
        )
        chosen = st.multiselect(
            "Дополнительные услуги",
            list(services),
            format_func=lambda key: (
                f"{services[key]['name']} · {money(services[key]['daily_rate'])}/сут."
            ),
        )
        if st.form_submit_button("Забронировать", type="primary"):
            times = closest_window(found["hours"]) if found["hours"] else found["window"]
            created = api(
                "/bookings",
                body=times | {"car_id": selected, "tariff_id": tariff, "service_ids": chosen},
            )
            details = api(f"/bookings/{created['id']}")
            st.session_state.pop("search_results", None)
            saved(f"Бронь № {created['id']} оформлена. Выдача с {local(details['starts_at'])} МСК.")


def my_bookings() -> None:
    st.subheader("Мои брони")
    bookings = api("/bookings", params={"limit": 50})["items"]
    if bookings:
        show_rows(
            [
                row
                | {
                    "starts_at": local(row["starts_at"]),
                    "ends_at": local(row["ends_at"]),
                    "status": STATES[row["status"]],
                }
                for row in bookings
            ],
            {
                "id": "Бронь",
                "car_id": "Автомобиль",
                "starts_at": "Выдача, МСК",
                "ends_at": "Возврат, МСК",
                "status": "Статус",
            },
        )
    else:
        st.info("У вас пока нет бронирований.")
    confirmed = {row["id"]: row for row in bookings if row["status"] == "confirmed"}
    if confirmed:
        selected = st.selectbox("Бронь для изменения", list(confirmed))
        if st.button("Отменить бронь"):
            api(f"/bookings/{selected}/cancel", method="POST")
            saved("Бронь отменена.")
    st.subheader("Мои договоры")
    rentals = api("/rentals", params={"limit": 30})["items"]
    if rentals:
        show_rows(
            [
                row | {"issued_at": local(row["issued_at"]), "state": STATES[row["state"]]}
                for row in rentals
            ],
            {"id": "Договор", "booking_id": "Бронь", "issued_at": "Выдан, МСК", "state": "Статус"},
        )


def licenses() -> None:
    st.subheader("Водительское удостоверение")
    records = api("/customers/me/licenses")
    if records:
        show_rows(
            records,
            {
                "issuing_country": "Страна",
                "license_number": "Номер",
                "issued_on": "Выдано",
                "expires_on": "Действует до",
            },
        )
    today = datetime.now(MOSCOW).date()
    with st.form("license", clear_on_submit=True):
        country = st.text_input("Код страны", "RU", max_chars=2)
        number = st.text_input("Номер удостоверения")
        issued = st.date_input("Дата выдачи", value=today - timedelta(days=365), max_value=today)
        expires = st.date_input("Действует до", value=today + timedelta(days=365))
        if st.form_submit_button("Добавить удостоверение"):
            api(
                "/customers/me/licenses",
                body={
                    "issuing_country": country.strip().upper(),
                    "license_number": number.strip().upper(),
                    "issued_on": issued.isoformat(),
                    "expires_on": expires.isoformat(),
                },
            )
            saved("Удостоверение добавлено.")


def issue() -> None:
    st.subheader("Выдача автомобиля")
    bookings = {
        row["id"]: row
        for row in api("/bookings", params={"status": "confirmed", "limit": 100})["items"]
    }
    if not bookings:
        st.info("Нет подтверждённых броней.")
        return
    identifier = st.selectbox(
        "Подтверждённая бронь",
        list(bookings),
        format_func=lambda key: (
            f"№ {key} · авто {bookings[key]['car_id']} · {local(bookings[key]['starts_at'])} МСК"
        ),
    )
    available = {row["id"]: row for row in api(f"/bookings/{identifier}/licenses")}
    if not available:
        st.info("Клиенту нужно добавить водительское удостоверение.")
        return
    car = api(f"/cars/{bookings[identifier]['car_id']}")
    with st.form("issue"):
        license_id = st.selectbox(
            "Удостоверение",
            list(available),
            format_func=lambda key: available[key]["license_number"],
        )
        mileage = st.number_input(
            "Пробег при выдаче, км", min_value=0, value=car["mileage_km"], step=1
        )
        if st.form_submit_button("Выдать автомобиль", type="primary"):
            rental = api(
                f"/bookings/{identifier}/issue",
                body={"driver_license_id": license_id, "mileage_km": mileage},
            )
            saved(f"Автомобиль выдан по договору № {rental['id']}.")


def payment(
    rental: int,
    kind: str,
    amount: Decimal,
    movements: list[dict[str, Any]],
    original: int | None = None,
) -> None:
    snapshot = max((row["id"] for row in movements), default=0)
    key = uuid5(NAMESPACE_URL, f"carrental-demo/{rental}/{kind}/{amount}/{original}/{snapshot}")
    api(
        f"/rentals/{rental}/payments",
        body={
            "kind": kind,
            "amount": str(amount),
            "operation_key": str(key),
            "original_payment_id": original,
        },
    )


def rentals() -> None:
    st.subheader("Возврат и расчёт")
    active: dict[int, dict[str, Any]] = {}
    for state in ("on_rent", "awaiting_settlement"):
        page = api("/rentals", params={"state": state, "limit": 100})
        for contract in page["items"]:
            active[contract["id"]] = contract
    if not active:
        st.info("Нет договоров в аренде или в ожидании расчёта.")
        return
    identifier = st.selectbox(
        "Договор",
        list(active),
        format_func=lambda key: (
            f"№ {key} · авто {active[key]['car_id']} · {STATES[active[key]['state']]}"
        ),
    )
    if identifier is None:
        return
    contract = api(f"/rentals/{identifier}")
    balance = contract["balance"]
    rent_due, deposit_due = Decimal(balance["rental_due"]), Decimal(balance["deposit_due"])
    left, right = st.columns(2)
    left.metric("Остаток по аренде", money(rent_due))
    right.metric("Залог к возврату", money(deposit_due))
    if contract["state"] == "on_rent":
        car = api(f"/cars/{contract['car_id']}")
        with st.form("return"):
            mileage = st.number_input(
                "Пробег при возврате, км", min_value=0, value=car["mileage_km"], step=1
            )
            notes = st.text_input("Результат осмотра")
            damage = st.number_input("Начисление за повреждения, ₽", 0.0, step=100.0, format="%.2f")
            if st.form_submit_button("Принять автомобиль", type="primary"):
                api(
                    f"/rentals/{identifier}/return",
                    body={
                        "mileage_km": mileage,
                        "notes": notes or None,
                        "damage_amount": f"{damage:.2f}",
                    },
                )
                saved("Возврат оформлен. Можно завершить расчёт.")
        return
    movements = api(f"/rentals/{identifier}/payments")
    if rent_due > 0 and st.button("Зарегистрировать оплату", type="primary"):
        payment(identifier, "rental_payment", rent_due, movements)
        saved("Оплата зарегистрирована.")
    for receipt in (row for row in movements if row["kind"] == "deposit_received"):
        original = receipt["id"]
        refunded = sum(
            Decimal(row["amount"]) for row in movements if row["original_payment_id"] == original
        )
        remaining = Decimal(receipt["amount"]) - refunded
        if remaining > 0 and st.button(
            f"Вернуть {money(remaining)} из залога", key=f"refund_{original}"
        ):
            payment(identifier, "deposit_refund", remaining, movements, original)
            saved("Возврат залога зарегистрирован.")
    if rent_due == 0 and deposit_due == 0 and st.button("Закрыть договор", type="primary"):
        api(f"/rentals/{identifier}/close", method="POST")
        saved(f"Договор № {identifier} закрыт.")


def reports() -> None:
    st.subheader("Эффективность филиалов")
    today = datetime.now(UTC).date()
    period = st.date_input("Период отчёта", (today - timedelta(days=30), today))
    if len(period) != 2:
        st.info("Выберите начало и конец периода.")
        return
    branches = api(
        "/reports/15",
        params={
            "date_from": period[0].isoformat(),
            "date_to": (period[1] + timedelta(days=1)).isoformat(),
        },
    )
    st.metric("Чистая выручка", money(sum(Decimal(row["net_cash"]) for row in branches)))
    show_rows(
        [row | {"net_cash": money(row["net_cash"])} for row in branches],
        {
            "branch_name": "Филиал",
            "net_cash": "Чистая выручка",
            "bookings_created": "Брони",
            "rentals_issued": "Выдачи",
            "rentals_returned": "Возвраты",
            "rentals_closed": "Закрыто",
        },
    )
    st.caption("Дни отчёта — UTC. Выручка взята из последнего обновления дневной сводки.")


def main() -> None:
    st.set_page_config(page_title="CarRental", layout="centered")
    st.title("CarRental")
    message = st.session_state.pop("notice", None)
    if message:
        st.success(message)
    if st.session_state.pop("session_expired", False):
        st.warning("Сессия завершилась. Войдите снова.")
    try:
        if not st.session_state.get("token"):
            sign_in()
            return
        user = api("/auth/me")
        st.sidebar.caption(f"{user['username']} · {ROLES[user['role']]}")
        if st.sidebar.button("Выйти"):
            st.session_state.clear()
            st.rerun()
        pages = {
            "customer": {
                "Автомобили": book_car,
                "Мои брони": my_bookings,
                "Удостоверение": licenses,
            },
            "manager": {"Выдача": issue, "Договоры": rentals},
            "admin": {"Отчёт": reports, "Выдача": issue, "Договоры": rentals},
        }[user["role"]]
        pages[st.sidebar.radio("Раздел", list(pages))]()
    except ApiError as error:
        if error.status == 401 and st.session_state.get("token"):
            st.session_state.clear()
            st.session_state["session_expired"] = True
            st.rerun()
        st.error(str(error))


if __name__ == "__main__":
    main()
