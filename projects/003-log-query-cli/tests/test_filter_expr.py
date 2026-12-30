"""Unit tests for the filter expression lexer, parser, and evaluator."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from logquery.errors import FilterSyntaxError
from logquery.filter_expr import compile_filter
from logquery.models import LogRecord


def _make_record(**fields: object) -> LogRecord:
    ts = fields.pop("timestamp", datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc))
    level = fields.pop("level", "INFO")
    message = str(fields.pop("message", "ok"))
    return LogRecord(
        line_number=1,
        source_format="jsonl",
        raw="{}",
        timestamp=ts if isinstance(ts, datetime) or ts is None else None,
        level=str(level) if level is not None else None,
        message=message,
        fields=dict(fields),
    )


class FilterExprTests(unittest.TestCase):
    def test_comparisons_and_dotted_paths(self) -> None:
        rec = _make_record(status=502, latency_ms=145.5, http={"method": "POST", "path": "/api/v1/pay"})
        self.assertTrue(compile_filter("status >= 500")(rec))
        self.assertTrue(compile_filter("latency_ms > 100.0")(rec))
        self.assertTrue(compile_filter('http.method == "POST"')(rec))
        self.assertFalse(compile_filter('http.method == "GET"')(rec))
        self.assertTrue(compile_filter("http.path startswith '/api/'")(rec))
        self.assertTrue(compile_filter("http.path endswith '/pay'")(rec))

    def test_boolean_precedence_and_parentheses(self) -> None:
        rec = _make_record(level="INFO", status=200, service="billing")
        # AND binds tighter than OR: (False and True) or True -> True
        pred = compile_filter("level == 'ERROR' and service == 'auth' or status == 200")
        self.assertTrue(pred(rec))

        # Parentheses change grouping: False and (True or True) -> False
        pred_grouped = compile_filter("level == 'ERROR' and (service == 'auth' or status == 200)")
        self.assertFalse(pred_grouped(rec))

        # NOT / ! negation
        self.assertTrue(compile_filter("not (status >= 400)")(rec))
        self.assertTrue(compile_filter("! (level == ERROR)")(rec))

    def test_in_not_in_and_regex(self) -> None:
        rec = _make_record(status=503, path="/v2/Users/42")
        self.assertTrue(compile_filter("status in [500, 502, 503]")(rec))
        self.assertFalse(compile_filter("status not in [500, 502, 503]")(rec))
        self.assertTrue(compile_filter("status not in [200, 204]")(rec))
        self.assertTrue(compile_filter('path ~ "^/v2/Users/[0-9]+$"')(rec))
        self.assertTrue(compile_filter('path ~* "users"')(rec))
        self.assertTrue(compile_filter('path icontains "users"')(rec))
        self.assertTrue(compile_filter('path contains "Users"')(rec))

    def test_exists_missing_and_null_handling(self) -> None:
        rec = _make_record(user="alice", trace_id=None)
        self.assertTrue(compile_filter("exists user")(rec))
        self.assertFalse(compile_filter("exists trace_id")(rec))
        self.assertTrue(compile_filter("missing trace_id")(rec))
        self.assertTrue(compile_filter("missing unknown_field")(rec))
        self.assertTrue(compile_filter("trace_id == null")(rec))
        self.assertFalse(compile_filter("missing_num > 10")(rec))

    def test_timestamp_comparison(self) -> None:
        rec = _make_record(timestamp=datetime(2026, 12, 28, 12, 30, 0, tzinfo=timezone.utc))
        self.assertTrue(compile_filter('timestamp >= "2026-12-28T12:00:00Z"')(rec))
        self.assertFalse(compile_filter('timestamp < "2026-12-28T12:00:00Z"')(rec))

    def test_bool_does_not_equal_int(self) -> None:
        rec = _make_record(ok=True, count=1)
        self.assertFalse(compile_filter("ok == 1")(rec))
        self.assertTrue(compile_filter("ok == true")(rec))
        self.assertFalse(compile_filter("ok > 0")(rec))

    def test_syntax_errors_report_cleanly(self) -> None:
        bad_exprs = [
            "",
            "status ==",
            "(status == 200",
            'message == "unterminated',
            "path ~ '['",
            "status in [1, 2",
            "status == 200 extra",
        ]
        for expr in bad_exprs:
            with self.subTest(expr=expr):
                with self.assertRaises(FilterSyntaxError):
                    compile_filter(expr)


if __name__ == "__main__":
    unittest.main()
