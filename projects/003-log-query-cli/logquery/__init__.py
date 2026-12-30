"""Structured log analyzer supporting JSONL and Common Log Format."""

from .analytics import (
    FieldSummary,
    GroupRow,
    HistogramBucket,
    NumericStats,
    build_time_histogram,
    compute_group_stats,
    compute_numeric_stats,
    extract_metric_stats,
    inspect_records,
    parse_duration,
    percentile,
)
from .cli import run_cli
from .errors import FilterSyntaxError, LogQueryError, ParseError, QueryValidationError
from .filter_expr import compile_filter
from .formatter import resolve_color, sanitize_text
from .models import LogRecord, is_missing, resolve_field
from .parsers import iter_records, parse_clf_line, parse_jsonl_line, parse_line, parse_timestamp

__all__ = [
    "FieldSummary",
    "FilterSyntaxError",
    "GroupRow",
    "HistogramBucket",
    "LogQueryError",
    "LogRecord",
    "NumericStats",
    "ParseError",
    "QueryValidationError",
    "build_time_histogram",
    "compile_filter",
    "compute_group_stats",
    "compute_numeric_stats",
    "extract_metric_stats",
    "inspect_records",
    "is_missing",
    "iter_records",
    "parse_clf_line",
    "parse_duration",
    "parse_jsonl_line",
    "parse_line",
    "parse_timestamp",
    "percentile",
    "resolve_color",
    "resolve_field",
    "run_cli",
    "sanitize_text",
]
