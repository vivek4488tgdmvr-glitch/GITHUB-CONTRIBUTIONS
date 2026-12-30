# 003-log-query-cli

A zero-dependency Python 3.12 CLI for querying, aggregating, and visualizing structured JSONL and Apache/Nginx Common and Combined Log Format logs.

## Features

- **Format auto-detection**: Parses JSONL, Common Log Format (CLF), Combined Log Format, and `.gz` compressed files from file arguments or stdin.
- **Filter expressions**: Recursive-descent boolean filter engine supporting `==`, `!=`, `>`, `>=`, `<`, `<=`, `~` / `~*` (regex), `contains`, `icontains`, `startswith`, `endswith`, `in` / `not in`, `exists` / `missing`, `and` / `or` / `not`, parentheses, and dotted field paths (e.g. `http.method == "POST"`).
- **Time-window filtering & histograms**: Supports ISO-8601 timestamps, relative bounds (`--since -1h`), UTC-aligned buckets (`10s`, `1m`, `5m`, `1h`, `1d`), automatic bucket sizing, and per-bucket error counts and metric quantiles.
- **Percentiles & group-by stats**: Computes linear-interpolated quantiles (`p50`, `p90`, `p95`, `p99`, or custom `--percentiles`), `min`, `mean`, `max`, and per-group shares.
- **ANSI-safe output**: Strips CSI, OSC, DCS/APC, C0/C1 control sequences, and Unicode bidi overrides from untrusted log values before rendering aligned tables, CSV, JSON, or JSONL. Respects `NO_COLOR`, `--no-color`, non-TTY stdout, and `--ascii`.

## Usage

Run from `projects/003-log-query-cli/`:

```powershell
# Filter JSONL logs and show selected columns
python -m logquery query samples\app.jsonl --where 'status >= 500 and service == "billing"' --fields timestamp,service,status,latency_ms,message

# Summarize HTTP methods and byte-size percentiles on CLF/Combined logs
python -m logquery stats samples\access.clf --group-by method --metric bytes --percentiles 50,95,99

# Render a 1-minute time-window histogram with latency p50/p95
python -m logquery hist samples\app.jsonl --bucket 1m --metric latency_ms

# Discover fields and types across a log file
python -m logquery inspect samples\app.jsonl

# Pipe logs via stdin
Get-Content samples\app.jsonl | python -m logquery query --where 'level in ["WARN", "ERROR"]' --output jsonl
```

## Architecture

- `logquery/models.py` — `LogRecord` dataclass and dotted path lookup (`resolve_field`).
- `logquery/parsers.py` — JSONL, CLF/Combined, ISO/epoch/CLF timestamp parsing, and `.gz` stream reader.
- `logquery/filter_expr.py` — Tokenizer and recursive-descent parser compiling `--where` strings into predicates.
- `logquery/analytics.py` — Linear-interpolated percentiles, group-by aggregations, field inspection, and UTC-aligned time histograms.
- `logquery/formatter.py` — Terminal escape sequence sanitizer, table layout, CSV/JSONL serializers, and histogram renderer.
- `logquery/cli.py` — `argparse` subcommands (`query`, `stats`, `hist`, `inspect`) and exit-code handling (`0` ok, `1` I/O error, `2` syntax/parse/validation error).

## Running Tests

```powershell
cd projects/003-log-query-cli
python -m unittest discover -s tests -v
```

## Known Limits

- Records are buffered in memory per query so sorting, group-by shares, and exact linear-interpolated percentiles remain exact; multi-gigabyte streaming would require approximate sketches (e.g. t-digest) and external sorting.
- Gap-filling in `hist` is capped at 500 buckets by default (`MAX_HISTOGRAM_BUCKETS`); wider spans render only non-empty buckets.
