"""Command-line interface for logquery."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence, TextIO

from .analytics import (
    build_time_histogram,
    compute_group_stats,
    extract_metric_stats,
    format_duration,
    inspect_records,
    parse_duration,
)
from .errors import LogQueryError, ParseError, QueryValidationError
from .filter_expr import Predicate, compile_filter
from .formatter import (
    ColumnSpec,
    render_group_table,
    render_histogram,
    render_numeric_stats,
    render_records_csv,
    render_records_jsonl,
    render_records_table,
    render_table,
    resolve_color,
)
from .models import LogRecord, is_missing, resolve_field
from .parsers import VALID_FORMATS, iter_records, open_log_stream, parse_timestamp

_REL_TIME_RE = re.compile(r"^(?:now-|-)?(\d+)\s*(s|m|h|d|w)$", re.IGNORECASE)


def _normalize_argv(argv: Sequence[str]) -> list[str]:
    """Rewrite `--since -1h` / `--until -5m` to `--opt=val` so argparse accepts leading '-'."""
    normalized: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("--since", "--until") and i + 1 < len(argv):
            nxt = argv[i + 1]
            if nxt.startswith("-") and _REL_TIME_RE.match(nxt):
                normalized.append(f"{arg}={nxt}")
                i += 2
                continue
        normalized.append(arg)
        i += 1
    return normalized


def parse_time_bound(spec: str, now: datetime | None = None) -> datetime:
    """Parse an ISO-8601 timestamp or relative offset like '-1h' / 'now-30m'."""
    text = spec.strip()
    match = _REL_TIME_RE.match(text)
    if match:
        delta = parse_duration(f"{match.group(1)}{match.group(2)}")
        anchor = now if now is not None else datetime.now(tz=timezone.utc)
        return anchor - delta

    parsed = parse_timestamp(text)
    if parsed is None:
        raise QueryValidationError(
            f"invalid time bound {spec!r}; expected ISO-8601 timestamp or relative offset like '-1h'"
        )
    return parsed


def parse_percentiles_arg(raw: str) -> tuple[float, ...]:
    """Parse a comma-separated list of percentile numbers in (0, 100]."""
    parts = [p.strip().lstrip("pP") for p in raw.split(",") if p.strip()]
    if not parts:
        raise QueryValidationError("--percentiles must specify at least one percentile")
    result: list[float] = []
    for part in parts:
        try:
            val = float(part)
        except ValueError as exc:
            raise QueryValidationError(f"invalid percentile value {part!r}") from exc
        if val < 0 or val > 100:
            raise QueryValidationError(f"percentile out of range [0, 100]: {val}")
        result.append(val)
    return tuple(result)


def _read_all_records(
    sources: Sequence[str],
    *,
    fmt: str,
    strict: bool,
    stdin: TextIO,
) -> tuple[list[LogRecord], list[ParseError]]:
    errors: list[ParseError] = []
    records: list[LogRecord] = []
    on_error = "strict" if strict else "skip"
    targets = list(sources) if sources else ["-"]

    for target in targets:
        if target == "-":
            records.extend(iter_records(stdin, fmt=fmt, on_error=on_error, errors_out=errors))
            continue

        path = Path(target)
        if not path.exists():
            raise LogQueryError(f"input file not found: {target}")
        if path.is_dir():
            raise LogQueryError(f"input path is a directory, not a file: {target}")

        with open_log_stream(path) as handle:
            records.extend(iter_records(handle, fmt=fmt, on_error=on_error, errors_out=errors))

    return records, errors


def _filter_records(
    records: Iterable[LogRecord],
    *,
    predicate: Predicate | None,
    since: datetime | None,
    until: datetime | None,
) -> list[LogRecord]:
    matched: list[LogRecord] = []
    for rec in records:
        if since is not None:
            if rec.timestamp is None or rec.timestamp < since:
                continue
        if until is not None:
            if rec.timestamp is None or rec.timestamp > until:
                continue
        if predicate is not None and not predicate(rec):
            continue
        matched.append(rec)
    return matched


def _add_shared_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "inputs",
        nargs="*",
        help="Log file paths (.jsonl, .clf, .gz) or '-' for stdin (default: stdin)",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=VALID_FORMATS,
        default="auto",
        help="Input log format (default: auto)",
    )
    parser.add_argument(
        "-w",
        "--where",
        default=None,
        help="Filter expression, e.g. 'status >= 500 and path ~ \"^/api/\"'",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Include records at/after timestamp (ISO-8601 or relative like '-1h')",
    )
    parser.add_argument(
        "--until",
        default=None,
        help="Include records at/before timestamp (ISO-8601 or relative like '-5m')",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail immediately on malformed lines instead of skipping",
    )
    parser.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default="auto",
        help="ANSI styling mode for headers (default: auto)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI color output (equivalent to --color never)",
    )
    parser.add_argument(
        "--ascii",
        action="store_true",
        help="Use ASCII characters only for bars and separators",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="logquery",
        description="Analyze JSONL and Common/Combined Log Format logs from files or stdin.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # query
    p_query = sub.add_parser("query", help="Filter and display matching log records")
    _add_shared_flags(p_query)
    p_query.add_argument(
        "--fields",
        default=None,
        help="Comma-separated columns to show in table/csv output",
    )
    p_query.add_argument(
        "-n",
        "--limit",
        type=int,
        default=50,
        help="Max records to display (0 for unlimited, default: 50)",
    )
    p_query.add_argument(
        "--max-width",
        type=int,
        default=64,
        help="Max column width in table output (default: 64)",
    )
    p_query.add_argument(
        "-o",
        "--output",
        choices=("table", "jsonl", "json", "csv"),
        default="table",
        help="Output format (default: table)",
    )

    # stats
    p_stats = sub.add_parser("stats", help="Compute group counts and numeric percentiles")
    _add_shared_flags(p_stats)
    p_stats.add_argument(
        "-g",
        "--group-by",
        default=None,
        help="Field path to group records by (e.g. status, level, service)",
    )
    p_stats.add_argument(
        "-m",
        "--metric",
        default=None,
        help="Numeric field path for min/mean/percentiles/max (e.g. latency_ms, bytes)",
    )
    p_stats.add_argument(
        "--percentiles",
        default="50,90,95,99",
        help="Comma-separated percentiles to compute (default: 50,90,95,99)",
    )
    p_stats.add_argument(
        "-n",
        "--limit",
        type=int,
        default=20,
        help="Top N groups to display (default: 20)",
    )
    p_stats.add_argument(
        "-o",
        "--output",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table)",
    )

    # hist
    p_hist = sub.add_parser("hist", help="Render a time-window histogram")
    _add_shared_flags(p_hist)
    p_hist.add_argument(
        "-b",
        "--bucket",
        default=None,
        help="Bucket width such as 10s, 1m, 5m, 1h, 1d (default: auto)",
    )
    p_hist.add_argument(
        "-m",
        "--metric",
        default=None,
        help="Optional numeric field to report p50/p95 per time bucket",
    )
    p_hist.add_argument(
        "--no-fill-gaps",
        action="store_true",
        help="Omit zero-count time buckets between active intervals",
    )
    p_hist.add_argument(
        "-o",
        "--output",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table)",
    )

    # inspect
    p_inspect = sub.add_parser("inspect", help="Inspect detected formats, time span, and fields")
    _add_shared_flags(p_inspect)
    p_inspect.add_argument(
        "-o",
        "--output",
        choices=("table", "json"),
        default="table",
        help="Output format (default: table)",
    )

    return parser


def _stats_to_dict(stats: Any) -> dict[str, Any]:
    return {
        "count": stats.count,
        "missing": stats.missing,
        "min": stats.minimum,
        "mean": stats.mean,
        "stddev": stats.stddev,
        "percentiles": stats.percentiles,
        "max": stats.maximum,
    }


def _emit_parse_warnings(errors: list[ParseError], stderr: TextIO) -> None:
    if errors:
        stderr.write(
            f"warning: skipped {len(errors)} malformed line(s) (first: {errors[0]})\n"
        )


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    now: datetime | None = None,
) -> int:
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    err_stream = stderr if stderr is not None else sys.stderr

    parser = build_parser()
    try:
        raw_argv = list(argv) if argv is not None else sys.argv[1:]
        args = parser.parse_args(_normalize_argv(raw_argv))
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        color_mode = "never" if args.no_color else args.color
        use_color = resolve_color(color_mode, stream=out_stream)

        predicate = compile_filter(args.where) if args.where else None
        since = parse_time_bound(args.since, now=now) if args.since else None
        until = parse_time_bound(args.until, now=now) if args.until else None
        if since is not None and until is not None and since > until:
            raise QueryValidationError("--since must not be later than --until")

        raw_records, parse_errors = _read_all_records(
            args.inputs,
            fmt=args.format,
            strict=args.strict,
            stdin=in_stream,
        )
        records = _filter_records(
            raw_records,
            predicate=predicate,
            since=since,
            until=until,
        )

        if args.command == "query":
            if args.limit < 0:
                raise QueryValidationError("--limit must be non-negative")
            selected = records if args.limit == 0 else records[: args.limit]
            fields = (
                [f.strip() for f in args.fields.split(",") if f.strip()]
                if args.fields
                else None
            )

            if args.output == "json":
                out_stream.write(
                    json.dumps([r.to_dict() for r in selected], indent=2, ensure_ascii=False) + "\n"
                )
            elif args.output == "jsonl":
                rendered = render_records_jsonl(selected)
                if rendered:
                    out_stream.write(rendered + "\n")
            elif args.output == "csv":
                cols = fields or ["timestamp", "level", "message"]
                if not fields and selected:
                    from .formatter import infer_columns

                    cols = infer_columns(selected)
                out_stream.write(render_records_csv(cols, selected) + "\n")
            else:
                if not selected:
                    out_stream.write("No matching records.\n")
                else:
                    out_stream.write(
                        render_records_table(
                            selected,
                            fields=fields,
                            max_col_width=args.max_width,
                            use_color=use_color,
                        )
                        + "\n"
                    )
                    if len(records) > len(selected):
                        out_stream.write(
                            f"... showing {len(selected)} of {len(records)} matching records\n"
                        )

        elif args.command == "stats":
            pcts = parse_percentiles_arg(args.percentiles)
            metric_stats = (
                extract_metric_stats(records, args.metric, percentiles=pcts)
                if args.metric
                else None
            )
            group_total = len(records)
            group_rows = []
            if args.group_by:
                group_total, group_rows = compute_group_stats(
                    records,
                    args.group_by,
                    metric_field=args.metric,
                    percentiles=pcts,
                    limit=args.limit,
                )

            if args.output == "json":
                payload: dict[str, Any] = {
                    "matched_records": len(records),
                    "skipped_lines": len(parse_errors),
                }
                if metric_stats is not None:
                    payload["metric"] = {"field": args.metric, **_stats_to_dict(metric_stats)}
                if args.group_by:
                    payload["group_by"] = args.group_by
                    payload["groups"] = [
                        {
                            "key": row.key,
                            "count": row.count,
                            "share_pct": round(row.share_pct, 2),
                            **({"metric": _stats_to_dict(row.stats)} if row.stats is not None else {}),
                        }
                        for row in group_rows
                    ]
                out_stream.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            else:
                out_stream.write(f"matched_records: {len(records)}\n")
                if metric_stats is not None:
                    out_stream.write(
                        "\n" + render_numeric_stats(args.metric, metric_stats, use_color=use_color) + "\n"
                    )
                if args.group_by:
                    if not group_rows:
                        out_stream.write("\nNo matching records to group.\n")
                    else:
                        out_stream.write(
                            "\n"
                            + render_group_table(
                                args.group_by,
                                group_rows,
                                metric_name=args.metric,
                                use_color=use_color,
                            )
                            + "\n"
                        )
                        if len(group_rows) < group_total and args.limit > 0:
                            pass

        elif args.command == "hist":
            bucket_delta: timedelta | None = (
                parse_duration(args.bucket) if args.bucket else None
            )
            resolved_step, without_ts, buckets = build_time_histogram(
                records,
                bucket_size=bucket_delta,
                metric_field=args.metric,
                fill_gaps=not args.no_fill_gaps,
            )
            if args.output == "json":
                payload = {
                    "matched_records": len(records),
                    "without_timestamp": without_ts,
                    "bucket": format_duration(resolved_step),
                    "buckets": [
                        {
                            "start": b.start.isoformat(),
                            "end": b.end.isoformat(),
                            "count": b.count,
                            "error_count": b.error_count,
                            **({"metric": _stats_to_dict(b.stats)} if b.stats is not None else {}),
                        }
                        for b in buckets
                    ],
                }
                out_stream.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            else:
                out_stream.write(
                    render_histogram(
                        buckets,
                        resolved_step,
                        metric_name=args.metric,
                        use_color=use_color,
                        force_ascii=args.ascii,
                        stream=out_stream,
                    )
                    + "\n"
                )
                if without_ts:
                    out_stream.write(f"note: {without_ts} record(s) had no parseable timestamp\n")

        elif args.command == "inspect":
            summary = inspect_records(records)
            if args.output == "json":
                payload = {
                    "total_records": summary["total_records"],
                    "skipped_lines": len(parse_errors),
                    "formats": summary["formats"],
                    "timestamp_min": summary["timestamp_min"],
                    "timestamp_max": summary["timestamp_max"],
                    "fields": [
                        {
                            "name": f.name,
                            "present": f.present,
                            "types": list(f.types),
                            "sample": f.sample,
                        }
                        for f in summary["fields"]
                    ],
                }
                out_stream.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
            else:
                out_stream.write(f"total_records: {summary['total_records']}\n")
                out_stream.write(f"skipped_lines: {len(parse_errors)}\n")
                fmt_str = ", ".join(f"{k}={v}" for k, v in sorted(summary["formats"].items())) or "none"
                out_stream.write(f"formats: {fmt_str}\n")
                if summary["timestamp_min"] and summary["timestamp_max"]:
                    out_stream.write(
                        f"time_range: {summary['timestamp_min']} .. {summary['timestamp_max']}\n"
                    )
                if summary["fields"]:
                    cols = [
                        ColumnSpec("field"),
                        ColumnSpec("present", right_align=True),
                        ColumnSpec("types"),
                        ColumnSpec("sample"),
                    ]
                    rows = [
                        [f.name, f.present, ",".join(f.types), f.sample]
                        for f in summary["fields"]
                    ]
                    out_stream.write("\n" + render_table(cols, rows, use_color=use_color) + "\n")

        _emit_parse_warnings(parse_errors, err_stream)
        return 0
    except LogQueryError as exc:
        err_stream.write(f"error: {exc}\n")
        return exc.exit_code


def main() -> None:
    raise SystemExit(run_cli())


if __name__ == "__main__":
    main()
