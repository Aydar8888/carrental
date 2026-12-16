from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field

from .types import SortOrder


class Page(BaseModel):
    search: str = ""
    order: SortOrder = "asc"
    limit: int = Field(50, ge=1, le=100)
    offset: int = Field(0, ge=0)


class SearchPage(Page):
    search: str = Field("", max_length=120)


CrudPageQuery = Annotated[Page, Query()]
PageQuery = Annotated[SearchPage, Query()]


class DescendingPage(SearchPage):
    order: SortOrder = "desc"


DescendingQuery = Annotated[DescendingPage, Query()]
