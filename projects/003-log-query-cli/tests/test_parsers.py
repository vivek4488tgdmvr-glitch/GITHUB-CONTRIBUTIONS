"""Unit tests for JSONL, CLF, Combined, and gzip log parsers."""

from __future__ import annotations

import gzip
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from logquery.errors import ParseError, QueryValidationError
from logquery.parsers import (
    detect_format,
    iter_records,
    open_log_stream,
    parse_clf_line,
    parse_jsonl_line,
    parse_line,
    parse_timestamp,
)


class TimestampTests(unittest.TestCase):
    def test_iso_z_and_offset(self) -> None:
        ts_z = parse_timestamp("2026-12-28T10:15:30Z")
        self.assertEqual(ts_z, datetime(2026, 12, 28, 10, 15, 30, tzinfo=timezone.utc))

        ts_off = parse_timestamp("2026-12-28T12:15:30+02:00")
        assert ts_off is not None
        self.assertEqual(ts_off.astimezone(timezone.utc), ts_z)

    def test_epoch_seconds_and_millis(self) -> None:
        ts_sec = parse_timestamp(1700000000)
        ts_ms = parse_timestamp(1700000000000)
        self.assertEqual(ts_sec, ts_ms)
        self.assertIsNotNone(ts_sec)

    def test_clf_timestamp(self) -> None:
        ts = parse_timestamp("10/Oct/2000:13:55:36 -0700")
        assert ts is not None
        self.assertEqual(ts.astimezone(timezone.utc), datetime(2000, 10, 10, 20, 55, 36, tzinfo=timezone.utc))


class ParserTests(unittest.TestCase):
    def test_jsonl_nested_fields_and_aliases(self) -> None:
        line = '{"@timestamp":"2026-12-28T01:02:03Z","severity":"warn","msg":"slow query","http":{"status":200,"method":"GET"}}'
        rec = parse_jsonl_line(line, 1)
        self.assertEqual(rec.source_format, "jsonl")
        self.assertEqual(rec.level, "WARN")
        self.assertEqual(rec.message, "slow query")
        self.assertEqual(rec.get("http.status"), 200)
        self.assertEqual(rec.get("http.method"), "GET")
        self.assertEqual(rec.timestamp, datetime(2026, 12, 28, 1, 2, 3, tzinfo=timezone.utc))

    def test_jsonl_rejects_non_object_and_bad_json(self) -> None:
        with self.assertRaises(ParseError):
            parse_jsonl_line("[1, 2, 3]", 4)
        with self.assertRaises(ParseError):
            parse_jsonl_line("{broken", 5)

    def test_clf_and_combined_parsing(self) -> None:
        clf_line = '127.0.0.1 - frank [10/Oct/2000:13:55:36 -0700] "GET /apache_pb.gif HTTP/1.0" 200 2326'
        rec = parse_clf_line(clf_line, 1)
        self.assertEqual(rec.source_format, "clf")
        self.assertEqual(rec.get("host"), "127.0.0.1")
        self.assertEqual(rec.get("user"), "frank")
        self.assertIsNone(rec.get("ident"))
        self.assertEqual(rec.get("method"), "GET")
        self.assertEqual(rec.get("path"), "/apache_pb.gif")
        self.assertEqual(rec.get("status"), 200)
        self.assertEqual(rec.get("bytes"), 2326)

        combined_line = (
            '10.0.0.1 - - [28/Dec/2026:10:00:00 +0000] '
            '"POST /login HTTP/1.1" 302 - "https://app.test/" "Mozilla/5.0 \\"Custom\\""'
        )
        comb = parse_clf_line(combined_line, 2, require_combined=True)
        self.assertEqual(comb.source_format, "combined")
        self.assertIsNone(comb.get("bytes"))
        self.assertEqual(comb.get("referer"), "https://app.test/")
        self.assertEqual(comb.get("user_agent"), 'Mozilla/5.0 "Custom"')

    def test_require_combined_rejects_plain_clf(self) -> None:
        clf_line = '127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET / HTTP/1.0" 200 100'
        with self.assertRaises(ParseError):
            parse_clf_line(clf_line, 1, require_combined=True)

    def test_detect_format_and_iter_skip_vs_strict(self) -> None:
        self.assertEqual(detect_format('{"a": 1}'), "jsonl")
        self.assertEqual(
            detect_format('127.0.0.1 - - [10/Oct/2000:13:55:36 -0700] "GET / HTTP/1.0" 200 100'),
            "clf",
        )
        lines = [
            "",
            '{"timestamp":"2026-12-28T00:00:00Z","level":"INFO","message":"ok"}',
            "not valid json",
            '{"timestamp":"2026-12-28T00:01:00Z","level":"ERROR","message":"boom"}',
        ]
        errs: list[ParseError] = []
        recs = list(iter_records(lines, fmt="auto", on_error="skip", errors_out=errs))
        self.assertEqual(len(recs), 2)
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0].line_number, 3)

        with self.assertRaises(ParseError):
            list(iter_records(lines, fmt="auto", on_error="strict"))

    def test_invalid_format_raises_validation_error(self) -> None:
        with self.assertRaises(QueryValidationError):
            parse_line('{"a":1}', 1, fmt="xml")

    def test_gzip_stream_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gz_path = Path(tmp) / "sample.jsonl.gz"
            with gzip.open(gz_path, "wt", encoding="utf-8") as fh:
                fh.write('{"level":"info","message":"compressed"}\n')
            with open_log_stream(gz_path) as stream:
                recs = list(iter_records(stream))
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0].message, "compressed")


if __name__ == "__main__":
    unittest.main()
