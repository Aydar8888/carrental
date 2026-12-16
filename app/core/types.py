from collections.abc import Mapping
from typing import Any, Literal

from psycopg import Connection

Row = dict[str, Any]
DatabaseConnection = Connection[Row]
QueryParams = tuple[object, ...] | Mapping[str, object]
SortOrder = Literal["asc", "desc"]
