"""Normalized log record model and field lookup utilities."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

_MISSING = object()


@dataclass(frozen=True, slots=True)
class LogRecord:
    """Normalized representation of a single parsed log entry."""

    line_number: int
    source_format: str
    raw: str
    timestamp: datetime | None = None
    level: str | None = None
    message: str = ""
    fields: dict[str, Any] = field(default_factory=dict)

    def get(self, path: str, default: Any = None) -> Any:
        """Resolve a top-level attribute or dotted nested field path."""
        value = resolve_field(self, path)
        return default if value is _MISSING else value

    def has(self, path: str) -> bool:
        """Return True if the field path exists on this record."""
        return resolve_field(self, path) is not _MISSING

    def to_dict(self) -> dict[str, Any]:
        """Serialize record into a JSON-compatible dictionary."""
        out: dict[str, Any] = {}
        if self.timestamp is not None:
            out["timestamp"] = self.timestamp.isoformat()
        if self.level is not None:
            out["level"] = self.level
        if self.message:
            out["message"] = self.message
        for key, value in self.fields.items():
            if key not in out:
                out[key] = value
        return out


def resolve_field(record: LogRecord, path: str) -> Any:
    """Resolve `path` against `record` metadata and nested `fields`.

    Returns `_MISSING` sentinel when any segment is absent.
    """
    if not path:
        return _MISSING

    if path == "timestamp":
        return record.timestamp if record.timestamp is not None else _MISSING
    if path == "level":
        return record.level if record.level is not None else _MISSING
    if path == "message":
        return record.message
    if path == "line_number":
        return record.line_number
    if path == "source_format":
        return record.source_format

    # Direct key match handles flat keys containing dots (e.g. "http.status").
    if path in record.fields:
        return record.fields[path]

    current: Any = record.fields
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list):
            try:
                index = int(part)
            except ValueError:
                return _MISSING
            if -len(current) <= index < len(current):
                current = current[index]
            else:
                return _MISSING
        else:
            return _MISSING
    return current


def is_missing(value: Any) -> bool:
    """Return True if a value returned by resolve_field is the missing sentinel."""
    return value is _MISSING
