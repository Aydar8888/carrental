from pydantic import BaseModel

from .database import direction, one, query
from .pagination import Page
from .types import Row


class CrudRepository:
    """Идентификаторы задаются кодом при регистрации маршрутов."""

    def __init__(
        self,
        table: str,
        model: type[BaseModel],
        search_field: str,
        edit_model: type[BaseModel],
    ) -> None:
        """Составляет список полей для вставки и изменения по моделям ресурса."""
        self.table = table
        self.search_field = search_field
        self.fields = ", ".join(model.model_fields)
        self.placeholders = ", ".join(["%s"] * len(model.model_fields))
        self.assignments = ", ".join(f"{key} = %s" for key in edit_model.model_fields)

    def listing(self, page: Page) -> list[Row]:
        """Ищет подстроку в настроенном поле и выбирает страницу по порядку идентификаторов."""
        return query(
            f"""
            SELECT *
            FROM {self.table}
            WHERE {self.search_field} ILIKE %s
            ORDER BY id {direction(page.order)}
            LIMIT %s OFFSET %s
            """,
            (f"%{page.search}%", page.limit, page.offset),
        )

    def detail(self, item_id: int) -> Row:
        """Выбирает одну запись таблицы по первичному ключу."""
        return one(f"SELECT * FROM {self.table} WHERE id = %s", (item_id,))

    def create(self, data: BaseModel) -> Row:
        """Вставляет значения модели в порядке объявления полей."""
        return one(
            f"""
            INSERT INTO {self.table} ({self.fields})
            VALUES ({self.placeholders})
            RETURNING *
            """,
            tuple(data.model_dump().values()),
        )

    def update(self, item_id: int, data: BaseModel) -> Row:
        """Обновляет только поля, перечисленные в модели редактирования."""
        return one(
            f"""
            UPDATE {self.table}
            SET {self.assignments}
            WHERE id = %s
            RETURNING *
            """,
            (*data.model_dump().values(), item_id),
        )

    def delete(self, item_id: int) -> Row:
        """Удаляет строку по первичному ключу и возвращает её идентификатор."""
        return one(f"DELETE FROM {self.table} WHERE id = %s RETURNING id", (item_id,))
