from fastapi import APIRouter
from pydantic import BaseModel, PositiveInt

from .pagination import CrudPageQuery
from .repository import CrudRepository
from .types import Row


def register(
    router: APIRouter,
    table: str,
    model: type[BaseModel],
    search_field: str,
    edit_model: type[BaseModel] | None = None,
) -> None:
    """Добавляет маршруты списка, просмотра, создания, изменения и удаления записей."""
    path = "/" + table.replace("_", "-")
    routes = APIRouter(prefix=path)
    edit_model = edit_model or model
    repository = CrudRepository(table, model, search_field, edit_model)

    @routes.get("")
    def listing(page: CrudPageQuery) -> list[Row]:
        """Возвращает страницу записей с поиском и сортировкой по идентификатору."""
        return repository.listing(page)

    @routes.get("/{item_id}")
    def detail(item_id: PositiveInt) -> Row:
        """Показывает запись с указанным идентификатором."""
        return repository.detail(item_id)

    @routes.post("", status_code=201)
    def create(data: model) -> Row:  # type: ignore[valid-type]
        """Создаёт запись и возвращает сохранённые поля."""
        return repository.create(data)

    @routes.put("/{item_id}")
    def update(item_id: PositiveInt, data: edit_model) -> Row:  # type: ignore[valid-type]
        """Заменяет доступные для редактирования поля записи."""
        return repository.update(item_id, data)

    @routes.delete("/{item_id}")
    def delete(item_id: PositiveInt) -> Row:
        """Удаляет запись и возвращает её идентификатор."""
        return repository.delete(item_id)

    router.include_router(routes)
