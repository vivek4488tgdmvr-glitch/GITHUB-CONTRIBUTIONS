"""Numeric percentiles, group-by summaries, field inspection, and time histograms."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Sequence

from .errors import QueryValidationError
from .models import LogRecord, is_missing, resolve_field

_DURATION_RE = re.compile(r"^\s*(\d+)\s*(s|m|h|d|w)\s*$", re.IGNORECASE)

_UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 604800,
}

_AUTO_STEPS_SECONDS = (
    1,
    5,
    10,
    30,
    60,
    300,
    900,
    1800,
    3600,
    21600,
    86400,
)

MAX_HISTOGRAM_BUCKETS = 500


@dataclass(frozen=True, slots=True)
class NumericStats:
    count: int
    missing: int
    minimum: float | None
    maximum: float | None
    mean: float | None
    total: float
    stddev: float | None
    percentiles: dict[str, float]


@dataclass(frozen=True, slots=True)
class GroupRow:
    key: str
    count: int
    share_pct: float
    stats: NumericStats | None = None


@dataclass(frozen=True, slots=True)
class HistogramBucket:
    start: datetime
    end: datetime
    count: int
    error_count: int
    stats: NumericStats | None = None


@dataclass(frozen=True, slots=True)
class FieldSummary:
    name: str
    present: int
    types: tuple[str, ...]
    sample: str


def parse_duration(spec: str) -> timedelta:
    """Parse a positive duration string like '30s', '5m', '1h', or '2d'."""
    match = _DURATION_RE.match(spec)
    if not match:
        raise QueryValidationError(
            f"invalid duration {spec!r}; use a positive integer followed by s, m, h, d, or w (e.g. 5m)"
        )
    amount = int(match.group(1))
    unit = match.group(2).lower()
    if amount <= 0:
        raise QueryValidationError(f"duration must be greater than zero, got {spec!r}")
    return timedelta(seconds=amount * _UNIT_SECONDS[unit])


def format_duration(delta: timedelta) -> str:
    """Format a timedelta into a compact human unit string."""
    secs = int(delta.total_seconds())
    for unit, mult in (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if secs >= mult and secs % mult == 0:
            return f"{secs // mult}{unit}"
    return f"{secs}s"


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Compute linear-interpolated percentile q in [0, 100] on sorted values."""
    if not sorted_values:
        raise ValueError("cannot compute percentile of empty sequence")
    if q < 0 or q > 100:
        raise ValueError(f"percentile q must be between 0 and 100, got {q}")
    n = len(sorted_values)
    if n == 1:
        return float(sorted_values[0])
    idx = (q / 100.0) * (n - 1)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return float(sorted_values[lo])
    frac = idx - lo
    return float(sorted_values[lo] * (1.0 - frac) + sorted_values[hi] * frac)


def _format_pct_label(q: float) -> str:
    if float(q).is_integer():
        return f"p{int(q)}"
    return f"p{q:g}"


def _as_float(value: Any) -> float | None:
    if is_missing(value) or value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        try:
            num = float(value.strip())
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def compute_numeric_stats(
    values: Iterable[float],
    missing: int = 0,
    percentiles: Sequence[float] = (50, 90, 95, 99),
) -> NumericStats:
    """Compute summary statistics and quantiles over numeric values."""
    sorted_vals = sorted(float(v) for v in values)
    count = len(sorted_vals)
    if count == 0:
        return NumericStats(
            count=0,
            missing=missing,
            minimum=None,
            maximum=None,
            mean=None,
            total=0.0,
            stddev=None,
            percentiles={},
        )

    total = sum(sorted_vals)
    mean = total / count
    variance = sum((v - mean) ** 2 for v in sorted_vals) / count
    pct_map = {_format_pct_label(q): percentile(sorted_vals, q) for q in percentiles}
    return NumericStats(
        count=count,
        missing=missing,
        minimum=sorted_vals[0],
        maximum=sorted_vals[-1],
        mean=mean,
        total=total,
        stddev=math.sqrt(variance),
        percentiles=pct_map,
    )


def extract_metric_stats(
    records: Iterable[LogRecord],
    metric_field: str,
    percentiles: Sequence[float] = (50, 90, 95, 99),
) -> NumericStats:
    """Extract numeric values from `metric_field` across records and summarize."""
    nums: list[float] = []
    missing = 0
    for rec in records:
        val = _as_float(resolve_field(rec, metric_field))
        if val is None:
            missing += 1
        else:
            nums.append(val)
    return compute_numeric_stats(nums, missing=missing, percentiles=percentiles)


def _normalize_group_key(value: Any) -> str:
    if is_missing(value) or value is None:
        return "<missing>"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, ensure_ascii=True)
    return str(value)


def is_error_record(record: LogRecord) -> bool:
    """Return True if a record indicates an error level or HTTP 5xx status."""
    if record.level and record.level.upper() in ("ERROR", "FATAL", "CRITICAL", "ERR"):
        return True
    status = resolve_field(record, "status")
    if isinstance(status, int) and not isinstance(status, bool) and status >= 500:
        return True
    return False


def compute_group_stats(
    records: Iterable[LogRecord],
    group_field: str,
    metric_field: str | None = None,
    percentiles: Sequence[float] = (50, 95, 99),
    limit: int = 20,
) -> tuple[int, list[GroupRow]]:
    """Group records by `group_field`, returning total count and top GroupRows."""
    counts: Counter[str] = Counter()
    metric_buckets: dict[str, list[float]] = {}
    metric_missing: Counter[str] = Counter()
    total = 0

    for rec in records:
        total += 1
        key = _normalize_group_key(resolve_field(rec, group_field))
        counts[key] += 1
        if metric_field is not None:
            num = _as_float(resolve_field(rec, metric_field))
            if num is None:
                metric_missing[key] += 1
            else:
                metric_buckets.setdefault(key, []).append(num)

    if total == 0:
        return 0, []

    rows: list[GroupRow] = []
    for key, count in counts.most_common(limit if limit > 0 else None):
        stats = None
        if metric_field is not None:
            stats = compute_numeric_stats(
                metric_buckets.get(key, ()),
                missing=metric_missing[key],
                percentiles=percentiles,
            )
        rows.append(
            GroupRow(
                key=key,
                count=count,
                share_pct=(count / total) * 100.0,
                stats=stats,
            )
        )
    return total, rows


def choose_auto_bucket(timestamps: Sequence[datetime], target_buckets: int = 24) -> timedelta:
    """Select a clean bucket interval covering the timestamp span."""
    if len(timestamps) < 2:
        return timedelta(minutes=1)
    span_seconds = max(1.0, (max(timestamps) - min(timestamps)).total_seconds())
    ideal = span_seconds / max(1, target_buckets)
    for step in _AUTO_STEPS_SECONDS:
        if step >= ideal:
            return timedelta(seconds=step)
    return timedelta(days=1)


def build_time_histogram(
    records: Iterable[LogRecord],
    bucket_size: timedelta | None = None,
    metric_field: str | None = None,
    fill_gaps: bool = True,
    max_buckets: int = MAX_HISTOGRAM_BUCKETS,
) -> tuple[timedelta, int, list[HistogramBucket]]:
    """Aggregate timestamped records into fixed UTC-aligned time buckets.

    Returns `(resolved_bucket_size, skipped_without_timestamp, buckets)`.
    """
    timestamped: list[tuple[datetime, LogRecord]] = []
    without_ts = 0
    for rec in records:
        if rec.timestamp is None:
            without_ts += 1
        else:
            ts_utc = rec.timestamp.astimezone(timezone.utc)
            timestamped.append((ts_utc, rec))

    if not timestamped:
        resolved = bucket_size if bucket_size is not None else timedelta(minutes=1)
        return resolved, without_ts, []

    if bucket_size is None:
        bucket_size = choose_auto_bucket([ts for ts, _ in timestamped])

    step_sec = int(bucket_size.total_seconds())
    if step_sec <= 0:
        raise QueryValidationError("bucket size must be at least 1 second")

    counts: Counter[int] = Counter()
    errors: Counter[int] = Counter()
    metrics: dict[int, list[float]] = {}
    metric_missing: Counter[int] = Counter()

    for ts, rec in timestamped:
        epoch = int(ts.timestamp())
        bucket_epoch = (epoch // step_sec) * step_sec
        counts[bucket_epoch] += 1
        if is_error_record(rec):
            errors[bucket_epoch] += 1
        if metric_field is not None:
            num = _as_float(resolve_field(rec, metric_field))
            if num is None:
                metric_missing[bucket_epoch] += 1
            else:
                metrics.setdefault(bucket_epoch, []).append(num)

    min_epoch = min(counts)
    max_epoch = max(counts)
    estimated_buckets = ((max_epoch - min_epoch) // step_sec) + 1

    if fill_gaps and estimated_buckets <= max_buckets:
        epochs = list(range(min_epoch, max_epoch + 1, step_sec))
    else:
        epochs = sorted(counts)

    buckets: list[HistogramBucket] = []
    for epoch in epochs:
        start = datetime.fromtimestamp(epoch, tz=timezone.utc)
        end = start + timedelta(seconds=step_sec)
        stats = None
        if metric_field is not None:
            stats = compute_numeric_stats(
                metrics.get(epoch, ()),
                missing=metric_missing[epoch],
                percentiles=(50, 95),
            )
        buckets.append(
            HistogramBucket(
                start=start,
                end=end,
                count=counts[epoch],
                error_count=errors[epoch],
                stats=stats,
            )
        )

    return bucket_size, without_ts, buckets


def inspect_records(records: Iterable[LogRecord], sample_limit: int = 40) -> dict[str, Any]:
    """Summarize formats, timestamps, and discovered fields across records."""
    format_counts: Counter[str] = Counter()
    field_counts: Counter[str] = Counter()
    field_types: dict[str, set[str]] = {}
    field_samples: dict[str, str] = {}
    total = 0
    ts_min: datetime | None = None
    ts_max: datetime | None = None

    def _walk(prefix: str, obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                path = f"{prefix}.{k}" if prefix else str(k)
                if isinstance(v, dict):
                    _walk(path, v)
                else:
                    _record_field(path, v)
        else:
            _record_field(prefix, obj)

    def _record_field(name: str, val: Any) -> None:
        field_counts[name] += 1
        type_name = "null" if val is None else type(val).__name__
        field_types.setdefault(name, set()).add(type_name)
        if name not in field_samples and val is not None:
            text = str(val)
            field_samples[name] = text[:sample_limit] + ("..." if len(text) > sample_limit else "")

    for rec in records:
        total += 1
        format_counts[rec.source_format] += 1
        if rec.timestamp is not None:
            utc_ts = rec.timestamp.astimezone(timezone.utc)
            ts_min = utc_ts if ts_min is None or utc_ts < ts_min else ts_min
            ts_max = utc_ts if ts_max is None or utc_ts > ts_max else ts_max
        _walk("", rec.fields)

    fields = [
        FieldSummary(
            name=name,
            present=field_counts[name],
            types=tuple(sorted(field_types[name])),
            sample=field_samples.get(name, ""),
        )
        for name in sorted(field_counts)
    ]

    return {
        "total_records": total,
        "formats": dict(format_counts),
        "timestamp_min": ts_min.isoformat() if ts_min else None,
        "timestamp_max": ts_max.isoformat() if ts_max else None,
        "fields": fields,
    }
