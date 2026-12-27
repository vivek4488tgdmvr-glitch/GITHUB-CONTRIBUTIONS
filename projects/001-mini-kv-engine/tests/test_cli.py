import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from minikv.cli import main


class TestCLI(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_cli_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_dir = str(Path(tmp) / "db")
            snap_path = str(Path(tmp) / "snap.wal")

            self.assertEqual(self._run(db_dir, "set", "host", "127.0.0.1")[0], 0)
            self.assertEqual(self._run(db_dir, "set", "cfg", '{"retries":3}', "--json")[0], 0)

            code, out, _ = self._run(db_dir, "get", "host")
            self.assertEqual((code, out), (0, "127.0.0.1"))

            code, out, _ = self._run(db_dir, "keys", "--prefix", "c")
            self.assertEqual((code, out), (0, "cfg"))

            code, out, _ = self._run(db_dir, "stats")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["live_keys"], 2)

            self.assertEqual(self._run(db_dir, "compact")[0], 0)
            self.assertEqual(self._run(db_dir, "snapshot", snap_path)[0], 0)
            self.assertTrue(Path(snap_path).exists())

            self.assertEqual(self._run(db_dir, "del", "host")[0], 0)
            code, _, err = self._run(db_dir, "get", "host")
            self.assertEqual(code, 1)
            self.assertIn("not found", err)


if __name__ == "__main__":
    unittest.main()
