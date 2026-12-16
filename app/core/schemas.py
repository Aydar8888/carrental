from pydantic import BaseModel, ConfigDict


class Record(BaseModel):
    """Общие правила ввода для редактируемых записей."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
