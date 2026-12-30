"""Unit tests for percentiles, histograms, and ANSI-safe formatting."""

from __future__ import annotations

import io
import unittest
from datetime import datetime, timedelta, timezone

from logquery.analytics import (
    build_time_histogram,
    compute_group_stats,
    compute_numeric_stats,
    parse_duration,
    percentile,
)
from logquery.errors import QueryValidationError
from logquery.formatter import (
    ColumnSpec,
    render_group_table,
    render_histogram,
    render_table,
    resolve_color,
    sanitize_text,
)
from logquery.models import LogRecord


def _rec(minute: int, level: str = "INFO", status: int = 200, latency: float | None = None) -> LogRecord:
    fields: dict[str, object] = {"status": status}
    if latency is not None:
        fields["latency_ms"] = latency
    return LogRecord(
        line_number=minute + 1,
        source_format="jsonl",
        raw="{}",
        timestamp=datetime(2026, 12, 28, 10, minute, 15, tzinfo=timezone.utc),
        level=level,
        message="msg",
        fields=fields,
    )


class AnalyticsTests(unittest.TestCase):
    def test_percentile_linear_interpolation(self) -> None:
        vals = [10.0, 20.0, 30.0, 40.0]
        self.assertAlmostEqual(percentile(vals, 0), 10.0)
        self.assertAlmostEqual(percentile(vals, 50), 25.0)
        self.assertAlmostEqual(percentile(vals, 90), 37.0)
        self.assertAlmostEqual(percentile(vals, 100), 40.0)
        self.assertAlmostEqual(percentile([42.0], 99), 42.0)

    def test_numeric_stats_ignores_missing(self) -> None:
        stats = compute_numeric_stats([10.0, 20.0, 30.0], missing=2, percentiles=(50, 95))
        self.assertEqual(stats.count, 3)
        self.assertEqual(stats.missing, 2)
        self.assertEqual(stats.minimum, 10.0)
        self.assertEqual(stats.maximum, 30.0)
        self.assertAlmostEqual(stats.mean or 0.0, 20.0)
        self.assertAlmostEqual(stats.percentiles["p50"], 20.0)
        self.assertAlmostEqual(stats.percentiles["p95"], 29.0)

    def test_group_by_with_metric(self) -> None:
        recs = [
            _rec(0, status=200, latency=10),
            _rec(1, status=200, latency=30),
            _rec(2, status=500, latency=100),
        ]
        total, rows = compute_group_stats(recs, "status", metric_field="latency_ms", percentiles=(50, 95))
        self.assertEqual(total, 3)
        self.assertEqual(rows[0].key, "200")
        self.assertEqual(rows[0].count, 2)
        self.assertAlmostEqual(rows[0].share_pct, 66.666, places=2)
        assert rows[0].stats is not None
        self.assertAlmostEqual(rows[0].stats.percentiles["p50"], 20.0)

    def test_histogram_fills_gaps_and_counts_errors(self) -> None:
        recs = [
            _rec(0, level="INFO", status=200, latency=10),
            _rec(0, level="ERROR", status=500, latency=50),
            _rec(2, level="INFO", status=200, latency=20),
        ]
        step, without_ts, buckets = build_time_histogram(
            recs,
            bucket_size=timedelta(minutes=1),
            metric_field="latency_ms",
            fill_gaps=True,
        )
        self.assertEqual(step, timedelta(minutes=1))
        self.assertEqual(without_ts, 0)
        self.assertEqual([b.count for b in buckets], [2, 0, 1])
        self.assertEqual([b.error_count for b in buckets], [1, 0, 0])
        assert buckets[0].stats is not None
        self.assertAlmostEqual(buckets[0].stats.percentiles["p50"], 30.0)

    def test_parse_duration_validation(self) -> None:
        self.assertEqual(parse_duration("5m"), timedelta(minutes=5))
        self.assertEqual(parse_duration("2h"), timedelta(hours=2))
        with self.assertRaises(QueryValidationError):
            parse_duration("0m")
        with self.assertRaises(QueryValidationError):
            parse_duration("abc")


class FormatterTests(unittest.TestCase):
    def test_sanitize_strips_ansi_osc_and_controls(self) -> None:
        malicious = "\x1b[31mFAKE\x1b[0m\x1b]0;pwned\x07\r\nnext\tline\x00\u202ehidden"
        cleaned = sanitize_text(malicious)
        self.assertNotIn("\x1b", cleaned)
        self.assertNotIn("\x07", cleaned)
        self.assertNotIn("\n", cleaned)
        self.assertNotIn("\r", cleaned)
        self.assertNotIn("\u202e", cleaned)
        self.assertEqual(cleaned, "FAKE next linehidden")

    def test_render_table_alignment_and_truncation(self) -> None:
        out = render_table(
            [ColumnSpec("name"), ColumnSpec("count", right_align=True)],
            [["\x1b[31malpha\x1b[0m", 5], ["very_long_service_name", 120]],
            max_col_width=10,
            use_color=False,
        )
        lines = out.splitlines()
        self.assertNotIn("\x1b", out)
        self.assertIn("alpha", lines[2])
        self.assertIn("very_lo...", lines[3])
        self.assertTrue(lines[2].endswith("  5"))

    def test_render_histogram_ascii_mode(self) -> None:
        recs = [_rec(0), _rec(0), _rec(1)]
        step, _, buckets = build_time_histogram(recs, bucket_size=timedelta(minutes=1))
        text = render_histogram(buckets, step, force_ascii=True)
        self.assertIn("#", text)
        self.assertNotIn("█", text)

    def test_resolve_color_respects_non_tty_and_no_color(self) -> None:
        buf = io.StringIO()
        self.assertFalse(resolve_color("auto", stream=buf))
        self.assertTrue(resolve_color("always", stream=buf))
        self.assertFalse(resolve_color("never", stream=buf))

    def test_render_group_table_with_metrics(self) -> None:
        recs = [_rec(0, status=200, latency=15.0)]
        _, rows = compute_group_stats(recs, "status", metric_field="latency_ms")
        out = render_group_table("status", rows, metric_name="latency_ms")
        self.assertIn("latency_ms.p95", out)
        self.assertIn("100.0%", out)


if __name__ == "__main__":
    unittest.main()
