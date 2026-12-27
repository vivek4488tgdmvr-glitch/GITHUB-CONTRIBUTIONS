"""Append-only binary write-ahead log with CRC32 framing.

Record layout (big-endian):
    [crc32: 4B][op: 1B][expire_at: 8B float64][key_len: 4B][val_len: 4B][key][val]

CRC32 covers everything after the checksum field (header tail + key + value).
A truncated tail record is tolerated during replay so a crash mid-append does
not render the whole log unreadable; corruption followed by further bytes
raises CorruptRecordError.
"""

from __future__ import annotations

import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterator

OP_PUT = 1
OP_DELETE = 2

_HEADER_TAIL = struct.Struct(">BdII")
_CRC_PREFIX = struct.Struct(">I")
HEADER_SIZE = _CRC_PREFIX.size + _HEADER_TAIL.size


@dataclass(frozen=True, slots=True)
class WalRecord:
    op: int
    key: str
    value: bytes
    expire_at: float  # 0.0 means no expiry
    value_offset: int
    value_length: int
    record_size: int


def encode_record(op: int, key: str, value: bytes, expire_at: float = 0.0) -> bytes:
    """Serialize a single WAL frame including its CRC32 checksum."""
    key_bytes = key.encode("utf-8")
    tail = _HEADER_TAIL.pack(op, float(expire_at), len(key_bytes), len(value))
    body = tail + key_bytes + value
    crc = zlib.crc32(body) & 0xFFFFFFFF
    return _CRC_PREFIX.pack(crc) + body


class WriteAheadLog:
    """Manages appending, random value reads, and crash-safe replay of a WAL file."""

    def __init__(self, path: Path, sync_on_write: bool = True) -> None:
        self.path = Path(path)
        self.sync_on_write = sync_on_write
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Open binary read+write without truncating; appends seek explicitly.
        mode = "r+b" if self.path.exists() else "w+b"
        self._fp: BinaryIO = self.path.open(mode)
        self._fp.seek(0, os.SEEK_END)
        self.truncated_tail_bytes = 0

    def append(self, op: int, key: str, value: bytes, expire_at: float = 0.0) -> WalRecord:
        frame = encode_record(op, key, value, expire_at)
        self._fp.seek(0, os.SEEK_END)
        offset = self._fp.tell()
        self._fp.write(frame)
        self._fp.flush()
        if self.sync_on_write:
            os.fsync(self._fp.fileno())
        key_len = len(key.encode("utf-8"))
        return WalRecord(
            op=op,
            key=key,
            value=value,
            expire_at=float(expire_at),
            value_offset=offset + HEADER_SIZE + key_len,
            value_length=len(value),
            record_size=len(frame),
        )

    def read_slice(self, offset: int, length: int) -> bytes:
        self._fp.seek(offset, os.SEEK_SET)
        data = self._fp.read(length)
        if len(data) != length:
            from .errors import CorruptRecordError

            raise CorruptRecordError(
                f"Expected {length} bytes at offset {offset}, read {len(data)}"
            )
        return data

    def iter_records(self, truncate_corrupt_tail: bool = False) -> Iterator[WalRecord]:
        """Yield valid records from the start of the WAL.

        If a partial or corrupted frame is found strictly at EOF, iteration
        stops cleanly (and optionally truncates the broken tail bytes).
        """
        from .errors import CorruptRecordError

        self._fp.seek(0, os.SEEK_END)
        file_size = self._fp.tell()
        pos = 0
        self.truncated_tail_bytes = 0

        while pos < file_size:
            remaining = file_size - pos
            if remaining < HEADER_SIZE:
                self._handle_tail(pos, file_size, truncate_corrupt_tail)
                break

            self._fp.seek(pos, os.SEEK_SET)
            header = self._fp.read(HEADER_SIZE)
            (expected_crc,) = _CRC_PREFIX.unpack(header[:4])
            op, expire_at, key_len, val_len = _HEADER_TAIL.unpack(header[4:])
            record_size = HEADER_SIZE + key_len + val_len

            if op not in (OP_PUT, OP_DELETE) or pos + record_size > file_size:
                if pos + record_size > file_size:
                    self._handle_tail(pos, file_size, truncate_corrupt_tail)
                    break
                raise CorruptRecordError(f"Invalid WAL opcode {op} at offset {pos}")

            payload = self._fp.read(key_len + val_len)
            body = header[4:] + payload
            actual_crc = zlib.crc32(body) & 0xFFFFFFFF
            if actual_crc != expected_crc:
                # A bad CRC at the very end could be a torn write; verify by
                # checking whether there is still room after this frame.
                if pos + record_size == file_size:
                    self._handle_tail(pos, file_size, truncate_corrupt_tail)
                    break
                raise CorruptRecordError(
                    f"CRC mismatch at offset {pos}: expected {expected_crc:#x}, got {actual_crc:#x}"
                )

            key_bytes = payload[:key_len]
            val_bytes = payload[key_len:]
            try:
                key = key_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise CorruptRecordError(f"Invalid UTF-8 key at offset {pos}") from exc

            yield WalRecord(
                op=op,
                key=key,
                value=val_bytes,
                expire_at=expire_at,
                value_offset=pos + HEADER_SIZE + key_len,
                value_length=val_len,
                record_size=record_size,
            )
            pos += record_size

    def _handle_tail(self, pos: int, file_size: int, truncate: bool) -> None:
        self.truncated_tail_bytes = file_size - pos
        if truncate:
            self._fp.truncate(pos)
            self._fp.flush()
            if self.sync_on_write:
                os.fsync(self._fp.fileno())

    def size_bytes(self) -> int:
        self._fp.seek(0, os.SEEK_END)
        return self._fp.tell()

    def close(self) -> None:
        if not self._fp.closed:
            self._fp.flush()
            self._fp.close()
