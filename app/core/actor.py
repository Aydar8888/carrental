from contextvars import ContextVar

actor_id: ContextVar[int | None] = ContextVar("actor_id", default=None)
