"""ANSI-safe text sanitization, tabular formatting, and histogram rendering."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Sequence, TextIO

from .analytics import GroupRow, HistogramBucket, NumericStats, format_duration
from .models import LogRecord, is_missing, resolve_field

# Match OSC / DCS / SOS / PM / APC sequences terminated by BEL, ST (\x1b\\), or end-of-string.
_STRING_ESCAPE_RE = re.compile(r"\x1b[\]PX^_][^\x07\x1b]*(?:\x07|\x1b\\)?")
# Match CSI sequences (\x1b[ ... final byte).
_CSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
# Match remaining 2-byte ESC sequences.
_ESC_OTHER_RE = re.compile(r"\x1b[@-Z\\-_]|\x1b")
# Match C0 controls, DEL, C1 controls, and Unicode bidirectional override characters.
_CTRL_AND_BIDI_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def sanitize_text(value: Any) -> str:
    """Neutralize ANSI escape sequences, control characters, and newlines in log text."""
    if value is None or is_missing(value):
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    else:
        text = str(value)

    text = _STRING_ESCAPE_RE.sub("", text)
    text = _CSI_RE.sub("", text)
    text = _ESC_OTHER_RE.sub("", text)
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = _CTRL_AND_BIDI_RE.sub("", text)
    return text


def truncate_cell(text: str, max_width: int) -> str:
    """Truncate already-sanitized text to `max_width` characters."""
    if max_width <= 0 or len(text) <= max_width:
        return text
    if max_width <= 3:
        return text[:max_width]
    return text[: max_width - 3] + "..."


def resolve_color(mode: str = "auto", stream: TextIO | None = None) -> bool:
    """Determine whether ANSI styling should be emitted for structural UI elements."""
    if mode == "never" or os.environ.get("NO_COLOR"):
        return False
    if mode == "always":
        return True
    target = stream if stream is not None else sys.stdout
    isatty = getattr(target, "isatty", None)
    return bool(isatty and isatty())


def supports_unicode_blocks(stream: TextIO | None = None, force_ascii: bool = False) -> bool:
    """Return True if the output stream can safely encode Unicode block characters."""
    if force_ascii:
        return False
    target = stream if stream is not None else sys.stdout
    encoding = getattr(target, "encoding", None) or "utf-8"
    try:
        "█".encode(encoding)
        return True
    except (LookupError, UnicodeEncodeError):
        return False


def _style(text: str, code: str, use_color: bool) -> str:
    if not use_color or not text:
        return text
    return f"\x1b[{code}m{text}\x1b[0m"


@dataclass(frozen=True, slots=True)
class ColumnSpec:
    header: str
    right_align: bool = False


def render_table(
    columns: Sequence[ColumnSpec],
    rows: Sequence[Sequence[Any]],
    *,
    max_col_width: int = 64,
    use_color: bool = False,
) -> str:
    """Render rows as a crisp, ANSI-sanitized aligned table."""
    if not columns:
        return ""

    safe_headers = [sanitize_text(col.header) for col in columns]
    safe_rows: list[list[str]] = []
    for row in rows:
        safe_rows.append(
            [truncate_cell(sanitize_text(cell), max_col_width) for cell in row]
        )

    widths = [len(h) for h in safe_headers]
    for row in safe_rows:
        for idx, cell in enumerate(row):
            if idx < len(widths):
                widths[idx] = max(widths[idx], len(cell))

    def _format_row(cells: Sequence[str], header: bool = False) -> str:
        parts: list[str] = []
        for idx, col in enumerate(columns):
            cell = cells[idx] if idx < len(cells) else ""
            padded = cell.rjust(widths[idx]) if col.right_align else cell.ljust(widths[idx])
            if header:
                padded = _style(padded, "1", use_color)
            parts.append(padded)
        return "  ".join(parts).rstrip()

    lines = [_format_row(safe_headers, header=True)]
    lines.append("  ".join("-" * w for w in widths))
    for row in safe_rows:
        lines.append(_format_row(row))
    return "\n".join(lines)


def format_number(value: float | None, decimals: int = 2) -> str:
    """Format a numeric statistic cleanly without trailing noise."""
    if value is None:
        return "-"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.{decimals}f}"


def render_records_csv(fields: Sequence[str], records: Sequence[LogRecord]) -> str:
    """Render records as RFC 4180 CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(fields)
    for rec in records:
        row: list[str] = []
        for field in fields:
            val = resolve_field(rec, field)
            if is_missing(val) or val is None:
                row.append("")
            elif isinstance(val, datetime):
                row.append(val.isoformat())
            elif isinstance(val, (dict, list)):
                row.append(json.dumps(val, ensure_ascii=True, separators=(",", ":")))
            else:
                row.append(str(val))
        writer.writerow(row)
    return buf.getvalue().rstrip("\n")


def render_records_jsonl(records: Iterable[LogRecord]) -> str:
    """Render matching records as compact JSONL lines."""
    return "\n".join(json.dumps(rec.to_dict(), ensure_ascii=False) for rec in records)


def infer_columns(records: Sequence[LogRecord], requested: Sequence[str] | None = None) -> list[str]:
    """Select display columns from explicit list or common fields in records."""
    if requested:
        return list(requested)
    if not records:
        return ["timestamp", "level", "message"]

    sample_fmt = records[0].source_format
    if sample_fmt in ("clf", "combined"):
        cols = ["timestamp", "host", "method", "path", "status", "bytes"]
        if sample_fmt == "combined":
            cols.append("user_agent")
        return cols

    preferred = ["timestamp", "level", "service", "status", "latency_ms", "message"]
    chosen: list[str] = []
    for name in preferred:
        if any(not is_missing(resolve_field(r, name)) for r in records):
            chosen.append(name)

    if len(chosen) < 3:
        for rec in records[:20]:
            for key in rec.fields:
                if key not in chosen:
                    chosen.append(key)
                if len(chosen) >= 6:
                    break
            if len(chosen) >= 6:
                break

    return chosen or ["line_number", "message"]


def _is_numeric_column(col: str, records: Sequence[LogRecord]) -> bool:
    if col in ("line_number", "status", "bytes"):
        return True
    seen = 0
    numeric = 0
    for rec in records[:50]:
        val = resolve_field(rec, col)
        if is_missing(val) or val is None:
            continue
        seen += 1
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            numeric += 1
    return seen > 0 and numeric == seen


def render_records_table(
    records: Sequence[LogRecord],
    fields: Sequence[str] | None = None,
    *,
    max_col_width: int = 64,
    use_color: bool = False,
) -> str:
    """Render LogRecords as an ANSI-safe table."""
    cols = infer_columns(records, fields)
    specs = [ColumnSpec(c, right_align=_is_numeric_column(c, records)) for c in cols]
    rows: list[list[Any]] = []
    for rec in records:
        row: list[Any] = []
        for col in cols:
            val = resolve_field(rec, col)
            row.append("-" if is_missing(val) or val is None else val)
        rows.append(row)
    return render_table(specs, rows, max_col_width=max_col_width, use_color=use_color)


def render_numeric_stats(
    metric_name: str,
    stats: NumericStats,
    *,
    use_color: bool = False,
) -> str:
    """Render numeric summary and percentiles as a compact two-column table."""
    cols = [
        ColumnSpec("metric"),
        ColumnSpec("count", right_align=True),
        ColumnSpec("missing", right_align=True),
        ColumnSpec("min", right_align=True),
        ColumnSpec("mean", right_align=True),
    ]
    for label in stats.percentiles:
        cols.append(ColumnSpec(label, right_align=True))
    cols.append(ColumnSpec("max", right_align=True))

    row: list[Any] = [
        metric_name,
        stats.count,
        stats.missing,
        format_number(stats.minimum),
        format_number(stats.mean),
    ]
    for label in stats.percentiles:
        row.append(format_number(stats.percentiles[label]))
    row.append(format_number(stats.maximum))
    return render_table(cols, [row], use_color=use_color)


def render_group_table(
    group_field: str,
    rows: Sequence[GroupRow],
    *,
    metric_name: str | None = None,
    use_color: bool = False,
    max_col_width: int = 48,
) -> str:
    """Render group-by counts and optional per-group percentiles."""
    cols = [
        ColumnSpec(group_field),
        ColumnSpec("count", right_align=True),
        ColumnSpec("share%", right_align=True),
    ]
    if metric_name is not None:
        cols.extend(
            [
                ColumnSpec(f"{metric_name}.mean", right_align=True),
                ColumnSpec(f"{metric_name}.p50", right_align=True),
                ColumnSpec(f"{metric_name}.p95", right_align=True),
                ColumnSpec(f"{metric_name}.p99", right_align=True),
                ColumnSpec(f"{metric_name}.max", right_align=True),
            ]
        )

    table_rows: list[list[Any]] = []
    for item in rows:
        row: list[Any] = [item.key, item.count, f"{item.share_pct:.1f}%"]
        if metric_name is not None:
            st = item.stats
            if st is None or st.count == 0:
                row.extend(["-", "-", "-", "-", "-"])
            else:
                row.extend(
                    [
                        format_number(st.mean),
                        format_number(st.percentiles.get("p50")),
                        format_number(st.percentiles.get("p95")),
                        format_number(st.percentiles.get("p99")),
                        format_number(st.maximum),
                    ]
                )
        table_rows.append(row)

    return render_table(cols, table_rows, max_col_width=max_col_width, use_color=use_color)


def render_histogram(
    buckets: Sequence[HistogramBucket],
    bucket_step: Any,
    *,
    metric_name: str | None = None,
    bar_width: int = 28,
    use_color: bool = False,
    force_ascii: bool = False,
    stream: TextIO | None = None,
) -> str:
    """Render a time-window histogram with proportional bars."""
    if not buckets:
        return "No timestamped records matched."

    max_count = max(b.count for b in buckets)
    unicode_ok = supports_unicode_blocks(stream=stream, force_ascii=force_ascii)
    fill_char = "█" if unicode_ok else "#"

    cols = [
        ColumnSpec("window_utc"),
        ColumnSpec("count", right_align=True),
        ColumnSpec("errors", right_align=True),
    ]
    if metric_name is not None:
        cols.extend(
            [
                ColumnSpec(f"{metric_name}.p50", right_align=True),
                ColumnSpec(f"{metric_name}.p95", right_align=True),
            ]
        )
    cols.append(ColumnSpec(f"bar ({format_duration(bucket_step)})"))

    rows: list[list[Any]] = []
    for bucket in buckets:
        ts_label = bucket.start.strftime("%Y-%m-%d %H:%M:%SZ")
        if max_count > 0 and bucket.count > 0:
            filled = max(1, round((bucket.count / max_count) * bar_width))
        else:
            filled = 0
        bar = fill_char * filled
        row: list[Any] = [ts_label, bucket.count, bucket.error_count]
        if metric_name is not None:
            st = bucket.stats
            if st is None or st.count == 0:
                row.extend(["-", "-"])
            else:
                row.extend(
                    [
                        format_number(st.percentiles.get("p50")),
                        format_number(st.percentiles.get("p95")),
                    ]
                )
        row.append(bar)
        rows.append(row)

    # Render table first so alignment/sanitization handles everything uniformly,
    # then optionally colorize the non-empty bar column headers only.
    rendered = render_table(cols, rows, max_col_width=max(bar_width + 16, 40), use_color=use_color)
    return rendered
