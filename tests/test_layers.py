from unittest import TestCase
from unittest.mock import MagicMock, patch

from app.bookings import repository
from app.core.exceptions import InvalidInput
from app.customers.schemas import Registration
from app.customers.service import register_driver


class Layers(TestCase):
    def test_sorting_and_filter(self) -> None:
        """Проверяет передачу фильтров параметрами и отказ при неизвестной сортировке."""
        with patch.object(repository, "query") as query:
            repository.bookings(8, "confirmed", "desc", 10, 20)
            sql, params = query.call_args.args
            self.assertIn("ORDER BY booking_id DESC", sql)
            self.assertEqual(
                params,
                {"customer_id": 8, "status": "confirmed", "limit": 10, "offset": 20},
            )
            with self.assertRaises(InvalidInput):
                repository.bookings(None, None, "unknown", 10, 0)  # type: ignore[arg-type]
            query.assert_called_once()

    @patch("app.core.database.psycopg.connect")
    @patch("app.core.database.database_settings", return_value={})
    def test_registration_propagates_failure_to_transaction(
        self, settings: MagicMock, connect: MagicMock
    ) -> None:
        """Проверяет, что ошибка создания прав прерывает общую транзакцию регистрации."""
        data = Registration.model_validate(
            {
                "customer": {"full_name": "Анна Иванова", "phone": "+79990000000"},
                "license": {
                    "license_number": "123",
                    "issue_date": "2022-01-01",
                    "expiry_date": "2032-01-01",
                },
            }
        )
        connection = connect.return_value
        db = connection.__enter__.return_value
        cursor = db.execute.return_value
        cursor.fetchone.return_value = {"id": 17}
        db.execute.side_effect = [cursor, RuntimeError("license error")]
        with self.assertRaisesRegex(RuntimeError, "license error"):
            register_driver(data)
        connect.assert_called_once()
        self.assertEqual(db.execute.call_args.args[1][0], 17)
        self.assertIs(connection.__exit__.call_args.args[0], RuntimeError)
