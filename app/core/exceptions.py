class ApplicationError(Exception):
    pass


class InvalidInput(ApplicationError):
    pass


class NotFound(ApplicationError):
    pass


class Conflict(ApplicationError):
    pass


class DatabaseUnavailable(ApplicationError):
    pass


class Forbidden(ApplicationError):
    pass
