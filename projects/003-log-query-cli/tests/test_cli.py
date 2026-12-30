"""End-to-end CLI tests against JSONL, CLF, and stdin streams."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

from logquery.cli import run_cli

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = PROJECT_ROOT / "samples"


class CliTests(unittest.TestCase):
    def test_query_jsonl_sample_with_filter_and_json_output(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            [
                "query",
                str(SAMPLES_DIR / "app.jsonl"),
                "--where",
                'status >= 500 and service == "billing"',
                "--output",
                "json",
            ],
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        data = json.loads(out.getvalue())
        self.assertEqual(len(data), 2)
        self.assertEqual({row["status"] for row in data}, {500, 502})

    def test_stats_clf_sample_group_by_and_metric(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            [
                "stats",
                str(SAMPLES_DIR / "access.clf"),
                "--group-by",
                "method",
                "--metric",
                "bytes",
                "--percentiles",
                "50,95",
                "--output",
                "json",
            ],
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["matched_records"], 6)
        self.assertEqual(data["metric"]["count"], 5)
        self.assertEqual(data["metric"]["missing"], 1)
        self.assertEqual(data["groups"][0]["key"], "GET")
        self.assertEqual(data["groups"][0]["count"], 4)

    def test_hist_command_ascii_output(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            [
                "hist",
                str(SAMPLES_DIR / "app.jsonl"),
                "--bucket",
                "1m",
                "--metric",
                "latency_ms",
                "--ascii",
            ],
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("2026-12-28 10:00:00Z", text)
        self.assertIn("latency_ms.p95", text)
        self.assertIn("#", text)

    def test_inspect_command_discovers_nested_fields(self) -> None:
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["inspect", str(SAMPLES_DIR / "app.jsonl"), "--output", "json"],
            stdout=out,
            stderr=err,
        )
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["total_records"], 8)
        field_names = {f["name"] for f in data["fields"]}
        self.assertIn("http.path", field_names)
        self.assertIn("latency_ms", field_names)

    def test_stdin_ansi_sanitization_and_relative_time_bound(self) -> None:
        stdin = io.StringIO(
            '{"timestamp":"2026-12-28T09:50:00Z","level":"info","message":"old"}\n'
            '{"timestamp":"2026-12-28T11:30:00Z","level":"error","message":"\\u001b[31mred\\u001b[0m alert"}\n'
        )
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(
            ["query", "--since", "-1h", "--no-color"],
            stdin=stdin,
            stdout=out,
            stderr=err,
            now=datetime(2026, 12, 28, 12, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(code, 0)
        rendered = out.getvalue()
        self.assertNotIn("\x1b", rendered)
        self.assertIn("red alert", rendered)
        self.assertNotIn("old", rendered)

    def test_strict_mode_exits_with_code_2_on_bad_line(self) -> None:
        stdin = io.StringIO('{"level":"info","message":"ok"}\nnot-json\n')
        out = io.StringIO()
        err = io.StringIO()
        code = run_cli(["query", "--strict"], stdin=stdin, stdout=out, stderr=err)
        self.assertEqual(code, 2)
        self.assertIn("line 2:", err.getvalue())

    def test_subprocess_module_invocation(self) -> None:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "logquery",
                "query",
                str(SAMPLES_DIR / "access.clf"),
                "--where",
                "status >= 400",
                "--output",
                "csv",
            ],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        lines = proc.stdout.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("/api/checkout", proc.stdout)


if __name__ == "__main__":
    unittest.main()
