"""Custom exception types for logquery."""


class LogQueryError(Exception):
    """Base error for all logquery failures."""

    exit_code: int = 1


class ParseError(LogQueryError):
    """Raised when a log line fails strict parsing."""

    exit_code: int = 2

    def __init__(self, message: str, line_number: int | None = None) -> None:
        self.line_number = line_number
        prefix = f"line {line_number}: " if line_number is not None else ""
        super().__init__(f"{prefix}{message}")


class FilterSyntaxError(LogQueryError):
    """Raised when a --where filter expression is invalid."""

    exit_code: int = 2

    def __init__(self, message: str, position: int | None = None) -> None:
        self.position = position
        suffix = f" (at character {position})" if position is not None else ""
        super().__init__(f"{message}{suffix}")


class QueryValidationError(LogQueryError):
    """Raised when CLI query arguments or bounds are invalid."""

    exit_code: int = 2
