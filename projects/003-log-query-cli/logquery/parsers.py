"""Parsers for JSONL, Common Log Format (CLF), and Combined Log Format."""

from __future__ import annotations

import gzip
import json
import re
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

from .errors import ParseError, QueryValidationError
from .models import LogRecord

VALID_FORMATS = ("auto", "jsonl", "clf", "combined")

# CLF: %h %l %u %t "%r" %>s %b
# Combined adds: "%{Referer}i" "%{User-agent}i" (plus optional trailing tokens)
_CLF_PATTERN = re.compile(
    r'^(?P<host>\S+)\s+'
    r'(?P<ident>\S+)\s+'
    r'(?P<user>\S+)\s+'
    r'\[(?P<time>[^\]]+)\]\s+'
    r'"(?P<request>(?:\\.|[^"])*)"\s+'
    r'(?P<status>\d{3}|-)\s+'
    r'(?P<bytes>\d+|-)'
    r'(?:\s+"(?P<referer>(?:\\.|[^"])*)"\s+"(?P<user_agent>(?:\\.|[^"])*)")?'
    r'(?P<trailing>\s+.*)?$'
)

_CLF_TIME_FORMAT = "%d/%b/%Y:%H:%M:%S %z"

_TS_KEYS = ("timestamp", "@timestamp", "ts", "time", "datetime", "date")
_LEVEL_KEYS = ("level", "severity", "lvl", "log_level", "loglevel")
_MSG_KEYS = ("message", "msg", "error", "err", "event")


def parse_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 string, CLF timestamp, or Unix epoch into UTC-aware datetime."""
    if value is None or isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        # Treat magnitudes >= 1e12 as epoch milliseconds, otherwise epoch seconds.
        seconds = float(value) / 1000.0 if abs(float(value)) >= 1e12 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None

    if not isinstance(value, str):
        return None

    text = value.strip()
    if not text:
        return None

    # Numeric epoch string
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        try:
            return parse_timestamp(float(text))
        except ValueError:
            return None

    # CLF format: 10/Oct/2000:13:55:36 -0700
    if "/" in text and ":" in text and " " in text and "T" not in text:
        try:
            return datetime.strptime(text, _CLF_TIME_FORMAT)
        except ValueError:
            pass

    # ISO-8601 (supports trailing Z)
    iso_candidate = f"{text[:-1]}+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(iso_candidate)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def _unescape_quoted(text: str) -> str:
    return text.replace('\\"', '"').replace("\\\\", "\\")


def _parse_request_line(request: str) -> tuple[str | None, str | None, str | None]:
    parts = request.split()
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return parts[0], parts[1], None
    if len(parts) == 1 and parts[0]:
        return None, parts[0], None
    return None, None, None


def parse_jsonl_line(line: str, line_number: int) -> LogRecord:
    """Parse a single JSONL line into a normalized LogRecord."""
    try:
        payload = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ParseError(f"invalid JSON: {exc.msg}", line_number=line_number) from exc

    if not isinstance(payload, dict):
        raise ParseError("JSONL entry must be a JSON object", line_number=line_number)

    timestamp: datetime | None = None
    for key in _TS_KEYS:
        if key in payload:
            timestamp = parse_timestamp(payload[key])
            if timestamp is not None:
                break

    level: str | None = None
    for key in _LEVEL_KEYS:
        raw_level = payload.get(key)
        if isinstance(raw_level, str) and raw_level.strip():
            level = raw_level.strip().upper()
            break

    message = ""
    for key in _MSG_KEYS:
        raw_msg = payload.get(key)
        if raw_msg is not None:
            message = str(raw_msg)
            break

    return LogRecord(
        line_number=line_number,
        source_format="jsonl",
        raw=line,
        timestamp=timestamp,
        level=level,
        message=message,
        fields=payload,
    )


def parse_clf_line(line: str, line_number: int, require_combined: bool = False) -> LogRecord:
    """Parse a Common Log Format or Combined Log Format line."""
    match = _CLF_PATTERN.match(line)
    if not match:
        fmt_name = "Combined" if require_combined else "CLF"
        raise ParseError(f"line does not match {fmt_name} pattern", line_number=line_number)

    referer_raw = match.group("referer")
    ua_raw = match.group("user_agent")
    has_combined = referer_raw is not None and ua_raw is not None
    if require_combined and not has_combined:
        raise ParseError("line is missing Combined referer/user-agent fields", line_number=line_number)

    ts = parse_timestamp(match.group("time"))
    if ts is None:
        raise ParseError(f"invalid CLF timestamp: {match.group('time')!r}", line_number=line_number)

    request_raw = _unescape_quoted(match.group("request"))
    method, path, protocol = _parse_request_line(request_raw)

    status_raw = match.group("status")
    status = None if status_raw == "-" else int(status_raw)

    bytes_raw = match.group("bytes")
    size_bytes = None if bytes_raw == "-" else int(bytes_raw)

    ident = None if match.group("ident") == "-" else match.group("ident")
    user = None if match.group("user") == "-" else match.group("user")

    fields: dict[str, object] = {
        "host": match.group("host"),
        "ident": ident,
        "user": user,
        "request": request_raw,
        "method": method,
        "path": path,
        "protocol": protocol,
        "status": status,
        "bytes": size_bytes,
    }

    if has_combined:
        referer = _unescape_quoted(referer_raw)
        user_agent = _unescape_quoted(ua_raw)
        fields["referer"] = None if referer == "-" else referer
        fields["user_agent"] = None if user_agent == "-" else user_agent

    trailing = (match.group("trailing") or "").strip()
    if trailing:
        fields["extra"] = trailing

    fmt = "combined" if has_combined else "clf"
    return LogRecord(
        line_number=line_number,
        source_format=fmt,
        raw=line,
        timestamp=ts,
        level=None,
        message=request_raw,
        fields=fields,
    )


def detect_format(line: str) -> str:
    """Detect whether a non-empty log line is JSONL, Combined, or CLF."""
    stripped = line.lstrip()
    if stripped.startswith("{"):
        return "jsonl"
    match = _CLF_PATTERN.match(stripped)
    if match:
        if match.group("referer") is not None and match.group("user_agent") is not None:
            return "combined"
        return "clf"
    raise ParseError("unable to detect log format (expected JSONL or CLF/Combined)")


def parse_line(line: str, line_number: int, fmt: str = "auto") -> LogRecord:
    """Parse a single stripped log line using the requested or detected format."""
    if fmt not in VALID_FORMATS:
        raise QueryValidationError(f"unsupported format {fmt!r}; expected one of {', '.join(VALID_FORMATS)}")

    resolved_fmt = detect_format(line) if fmt == "auto" else fmt
    if resolved_fmt == "jsonl":
        return parse_jsonl_line(line, line_number)
    if resolved_fmt == "combined":
        return parse_clf_line(line, line_number, require_combined=True)
    return parse_clf_line(line, line_number, require_combined=False)


@contextmanager
def open_log_stream(path: str | Path) -> Iterator[Iterable[str]]:
    """Open a plain text or .gz log file safely with UTF-8 replacement fallback."""
    file_path = Path(path)
    if file_path.suffix.lower() == ".gz":
        with gzip.open(file_path, mode="rt", encoding="utf-8", errors="replace") as handle:
            yield handle
    else:
        with file_path.open(mode="rt", encoding="utf-8", errors="replace") as handle:
            yield handle


def iter_records(
    lines: Iterable[str],
    fmt: str = "auto",
    on_error: str = "skip",
    errors_out: list[ParseError] | None = None,
) -> Iterator[LogRecord]:
    """Yield parsed LogRecord instances from an iterable of raw text lines."""
    if fmt not in VALID_FORMATS:
        raise QueryValidationError(f"unsupported format {fmt!r}; expected one of {', '.join(VALID_FORMATS)}")
    if on_error not in ("skip", "strict"):
        raise QueryValidationError(f"unsupported error mode {on_error!r}; expected 'skip' or 'strict'")

    active_fmt = fmt
    for idx, raw_line in enumerate(lines, start=1):
        stripped = raw_line.rstrip("\r\n")
        if not stripped.strip():
            continue

        try:
            if active_fmt == "auto":
                detected = detect_format(stripped)
                # Lock in jsonl or clf family per stream after first valid line,
                # allowing mixed clf/combined lines under the clf parser.
                active_fmt = "jsonl" if detected == "jsonl" else "clf"
            yield parse_line(stripped, idx, fmt=active_fmt)
        except ParseError as exc:
            err = exc if exc.line_number is not None else ParseError(str(exc), line_number=idx)
            if on_error == "strict":
                raise err from exc
            if errors_out is not None:
                errors_out.append(err)
