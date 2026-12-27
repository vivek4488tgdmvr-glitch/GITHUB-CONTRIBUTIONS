import tempfile
import threading
import unittest
from pathlib import Path

from minikv import EngineClosedError, KeyNotFoundError, MiniKV


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestMiniKV(unittest.TestCase):
    def test_crud_and_typed_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False) as db:
                db.set("str", "hello")
                db.set("bytes", b"\x00\x01\xff")
                db.set("json", {"nested": [1, 2, 3], "ok": True})

                self.assertEqual(db.get("str"), "hello")
                self.assertEqual(db.get("bytes"), b"\x00\x01\xff")
                self.assertEqual(db.get("json"), {"nested": [1, 2, 3], "ok": True})
                self.assertTrue(db.exists("str"))
                self.assertTrue(db.delete("str"))
                self.assertFalse(db.delete("str"))
                self.assertIsNone(db.get("str", None))
                with self.assertRaises(KeyNotFoundError):
                    db.get("str")

    def test_persistence_across_reopen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False) as db:
                db.set("a", 1)
                db.set("b", 2)
                db.set("a", 10)
                db.delete("b")

            with MiniKV(tmp, sync_on_write=False) as db:
                self.assertEqual(db.get("a"), 10)
                self.assertFalse(db.exists("b"))
                self.assertEqual(db.keys(), ["a"])

    def test_ttl_expiry_and_reopen(self) -> None:
        clock = FakeClock(500.0)
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False, clock=clock) as db:
                db.set("short", "temp", ttl=10)
                db.set("long", "stay", ttl=60)
                clock.advance(9.9)
                self.assertEqual(db.get("short"), "temp")
                clock.advance(0.2)
                self.assertIsNone(db.get("short", None))
                self.assertEqual(db.keys(), ["long"])

            with MiniKV(tmp, sync_on_write=False, clock=clock) as db:
                self.assertEqual(db.keys(), ["long"])
                self.assertEqual(db.get("long"), "stay")

    def test_compact_reclaims_dead_bytes(self) -> None:
        clock = FakeClock(100.0)
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False, clock=clock) as db:
                for i in range(40):
                    db.set("hot", "x" * 120)
                db.set("ephemeral", "y" * 200, ttl=5)
                db.set("keep", {"v": 7})
                db.delete("missing")
                clock.advance(10)

                before = db.stats()
                self.assertGreater(before.dead_bytes, 0)
                reclaimed = db.compact()
                after = db.stats()

                self.assertGreater(reclaimed, 0)
                self.assertEqual(after.tombstones, 0)
                self.assertEqual(after.dead_bytes, 0)
                self.assertEqual(after.live_keys, 2)
                self.assertEqual(db.get("keep"), {"v": 7})
                self.assertEqual(db.get("hot"), "x" * 120)
                self.assertFalse(db.exists("ephemeral"))

    def test_batch_commits_or_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False) as db:
                with self.assertRaises(RuntimeError):
                    with db.batch() as tx:
                        tx.set("k1", "v1")
                        raise RuntimeError("abort")
                self.assertFalse(db.exists("k1"))

                with db.batch() as tx:
                    tx.set("k1", "v1")
                    tx.set("k2", "v2")
                self.assertEqual(db.scan(prefix="k"), [("k1", "v1"), ("k2", "v2")])

    def test_snapshot_and_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_dir = Path(tmp) / "src"
            snap_file = Path(tmp) / "backup.wal"
            dst_dir = Path(tmp) / "dst"

            with MiniKV(src_dir, sync_on_write=False) as db:
                db.set("alpha", "one")
                db.set("beta", [1, 2])
                db.snapshot(snap_file)
                db.set("alpha", "mutated")

            with MiniKV.restore(snap_file, dst_dir, sync_on_write=False) as restored:
                self.assertEqual(restored.get("alpha"), "one")
                self.assertEqual(restored.get("beta"), [1, 2])

    def test_concurrent_writers_and_readers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with MiniKV(tmp, sync_on_write=False) as db:
                errors: list[BaseException] = []

                def worker(wid: int) -> None:
                    try:
                        for i in range(25):
                            key = f"w{wid}:k{i}"
                            db.set(key, i)
                            self.assertEqual(db.get(key), i)
                    except BaseException as exc:  # pragma: no cover
                        errors.append(exc)

                threads = [threading.Thread(target=worker, args=(w,)) for w in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

                self.assertEqual(errors, [])
                self.assertEqual(db.stats().live_keys, 100)

    def test_closed_engine_rejects_operations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = MiniKV(tmp, sync_on_write=False)
            db.close()
            with self.assertRaises(EngineClosedError):
                db.get("x")


if __name__ == "__main__":
    unittest.main()
