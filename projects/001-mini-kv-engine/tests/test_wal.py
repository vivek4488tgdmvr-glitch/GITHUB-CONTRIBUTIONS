import tempfile
import unittest
from pathlib import Path

from minikv.errors import CorruptRecordError
from minikv.wal import OP_DELETE, OP_PUT, WriteAheadLog, encode_record


class TestWriteAheadLog(unittest.TestCase):
    def test_append_and_replay_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.wal"
            wal = WriteAheadLog(path, sync_on_write=False)
            wal.append(OP_PUT, "alpha", b"111", expire_at=0.0)
            wal.append(OP_PUT, "beta", b"2222", expire_at=1234.5)
            wal.append(OP_DELETE, "alpha", b"", expire_at=0.0)
            wal.close()

            reopened = WriteAheadLog(path, sync_on_write=False)
            records = list(reopened.iter_records())
            reopened.close()

            self.assertEqual(len(records), 3)
            self.assertEqual((records[0].op, records[0].key, records[0].value), (OP_PUT, "alpha", b"111"))
            self.assertEqual((records[1].op, records[1].key, records[1].expire_at), (OP_PUT, "beta", 1234.5))
            self.assertEqual((records[2].op, records[2].key), (OP_DELETE, "alpha"))

    def test_trailing_partial_write_is_truncated_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "partial.wal"
            good = encode_record(OP_PUT, "k1", b"value-one")
            torn = encode_record(OP_PUT, "k2", b"value-two")[:-3]
            path.write_bytes(good + torn)

            wal = WriteAheadLog(path, sync_on_write=False)
            records = list(wal.iter_records(truncate_corrupt_tail=True))
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].key, "k1")
            self.assertEqual(wal.truncated_tail_bytes, len(torn))
            self.assertEqual(wal.size_bytes(), len(good))
            wal.close()

    def test_corrupted_middle_record_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corrupt.wal"
            first = bytearray(encode_record(OP_PUT, "k1", b"one"))
            second = encode_record(OP_PUT, "k2", b"two")
            first[-1] ^= 0xFF
            path.write_bytes(bytes(first) + second)

            wal = WriteAheadLog(path, sync_on_write=False)
            try:
                with self.assertRaises(CorruptRecordError):
                    list(wal.iter_records())
            finally:
                wal.close()

    def test_corrupted_final_record_is_treated_as_torn_tail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "torn_tail_crc.wal"
            first = encode_record(OP_PUT, "k1", b"one")
            second = bytearray(encode_record(OP_PUT, "k2", b"two"))
            second[-1] ^= 0x0F
            path.write_bytes(first + bytes(second))

            wal = WriteAheadLog(path, sync_on_write=False)
            records = list(wal.iter_records(truncate_corrupt_tail=True))
            self.assertEqual([r.key for r in records], ["k1"])
            self.assertEqual(wal.truncated_tail_bytes, len(second))
            wal.close()


if __name__ == "__main__":
    unittest.main()
