"""Bitcask-style embedded key-value engine backed by an append-only WAL."""

from __future__ import annotations

import os
import shutil
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from .codec import decode_value, encode_value
from .errors import EngineClosedError, KeyNotFoundError
from .wal import OP_DELETE, OP_PUT, WriteAheadLog

_MISSING = object()
DATA_FILENAME = "data.wal"


@dataclass(frozen=True, slots=True)
class IndexEntry:
    value_offset: int
    value_length: int
    expire_at: float  # 0.0 means persistent
    record_size: int


@dataclass(frozen=True, slots=True)
class EngineStats:
    live_keys: int
    tombstones: int
    file_size_bytes: int
    dead_bytes: int
    truncated_tail_bytes: int

    @property
    def fragmentation_ratio(self) -> float:
        if self.file_size_bytes == 0:
            return 0.0
        return round(self.dead_bytes / self.file_size_bytes, 4)


class _BatchBuffer:
    """Collects mutations and flushes them under a single lock acquisition."""

    def __init__(self, engine: "MiniKV") -> None:
        self._engine = engine
        self._ops: list[tuple[str, str, Any, float | None]] = []

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        self._ops.append(("set", key, value, ttl))

    def delete(self, key: str) -> None:
        self._ops.append(("delete", key, None, None))


class MiniKV:
    """Thread-safe persistent key-value store with O(1) indexed reads.

    Values remain on disk in `data.wal`; the in-memory index holds only key
    names, byte offsets, lengths, and expiry timestamps.
    """

    def __init__(
        self,
        directory: str | Path,
        *,
        sync_on_write: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.data_path = self.directory / DATA_FILENAME
        self._sync_on_write = sync_on_write
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._closed = False
        self._index: dict[str, IndexEntry] = {}
        self._tombstones = 0
        self._dead_bytes = 0
        self._wal = WriteAheadLog(self.data_path, sync_on_write=sync_on_write)
        self._rebuild_index()

    def _ensure_open(self) -> None:
        if self._closed:
            raise EngineClosedError("MiniKV instance is closed")

    def _is_expired(self, entry: IndexEntry, now: float) -> bool:
        return entry.expire_at > 0.0 and now >= entry.expire_at

    def _rebuild_index(self) -> None:
        self._index.clear()
        self._tombstones = 0
        self._dead_bytes = 0
        now = self._clock()

        for rec in self._wal.iter_records(truncate_corrupt_tail=True):
            prev = self._index.get(rec.key)
            if rec.op == OP_PUT:
                if prev is not None:
                    self._dead_bytes += prev.record_size
                if rec.expire_at > 0.0 and now >= rec.expire_at:
                    self._index.pop(rec.key, None)
                    self._dead_bytes += rec.record_size
                else:
                    self._index[rec.key] = IndexEntry(
                        value_offset=rec.value_offset,
                        value_length=rec.value_length,
                        expire_at=rec.expire_at,
                        record_size=rec.record_size,
                    )
            elif rec.op == OP_DELETE:
                if prev is not None:
                    self._dead_bytes += prev.record_size
                    del self._index[rec.key]
                self._tombstones += 1
                self._dead_bytes += rec.record_size

    def _validate_key(self, key: str) -> None:
        if not isinstance(key, str) or not key:
            raise ValueError("Key must be a non-empty string")

    def _compute_expiry(self, ttl: float | None, now: float) -> float:
        if ttl is None:
            return 0.0
        if ttl <= 0:
            raise ValueError("ttl must be positive when provided")
        return now + float(ttl)

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        """Store a value under `key`, optionally expiring after `ttl` seconds."""
        self._validate_key(key)
        encoded = encode_value(value)
        with self._lock:
            self._ensure_open()
            now = self._clock()
            expire_at = self._compute_expiry(ttl, now)
            rec = self._wal.append(OP_PUT, key, encoded, expire_at=expire_at)
            prev = self._index.get(key)
            if prev is not None:
                self._dead_bytes += prev.record_size
            self._index[key] = IndexEntry(
                value_offset=rec.value_offset,
                value_length=rec.value_length,
                expire_at=expire_at,
                record_size=rec.record_size,
            )

    def get(self, key: str, default: Any = _MISSING) -> Any:
        """Return the value for `key`, or `default` if provided."""
        with self._lock:
            self._ensure_open()
            entry = self._index.get(key)
            if entry is None:
                if default is _MISSING:
                    raise KeyNotFoundError(key)
                return default
            if self._is_expired(entry, self._clock()):
                self._dead_bytes += entry.record_size
                del self._index[key]
                if default is _MISSING:
                    raise KeyNotFoundError(key)
                return default
            raw = self._wal.read_slice(entry.value_offset, entry.value_length)
            return decode_value(raw)

    def delete(self, key: str) -> bool:
        """Delete `key` by appending a tombstone. Returns True if it existed."""
        self._validate_key(key)
        with self._lock:
            self._ensure_open()
            entry = self._index.get(key)
            existed = False
            if entry is not None:
                if not self._is_expired(entry, self._clock()):
                    existed = True
                self._dead_bytes += entry.record_size
                del self._index[key]
            rec = self._wal.append(OP_DELETE, key, b"", expire_at=0.0)
            self._tombstones += 1
            self._dead_bytes += rec.record_size
            return existed

    def exists(self, key: str) -> bool:
        with self._lock:
            self._ensure_open()
            entry = self._index.get(key)
            if entry is None:
                return False
            if self._is_expired(entry, self._clock()):
                self._dead_bytes += entry.record_size
                del self._index[key]
                return False
            return True

    def keys(self, prefix: str = "") -> list[str]:
        """Return sorted live keys matching `prefix`."""
        with self._lock:
            self._ensure_open()
            now = self._clock()
            expired = [k for k, e in self._index.items() if self._is_expired(e, now)]
            for k in expired:
                self._dead_bytes += self._index[k].record_size
                del self._index[k]
            if not prefix:
                return sorted(self._index.keys())
            return sorted(k for k in self._index if k.startswith(prefix))

    def scan(self, prefix: str = "", limit: int | None = None) -> list[tuple[str, Any]]:
        """Return sorted `(key, value)` pairs matching `prefix`."""
        with self._lock:
            self._ensure_open()
            matched_keys = self.keys(prefix=prefix)
            if limit is not None:
                matched_keys = matched_keys[: max(0, limit)]
            results: list[tuple[str, Any]] = []
            for key in matched_keys:
                entry = self._index[key]
                raw = self._wal.read_slice(entry.value_offset, entry.value_length)
                results.append((key, decode_value(raw)))
            return results

    @contextmanager
    def batch(self) -> Iterator[_BatchBuffer]:
        """Buffer multiple writes and commit them only if the block exits cleanly."""
        buf = _BatchBuffer(self)
        yield buf
        with self._lock:
            self._ensure_open()
            now = self._clock()
            # Validate everything before appending any frame.
            prepared: list[tuple[int, str, bytes, float]] = []
            for op, key, value, ttl in buf._ops:
                self._validate_key(key)
                if op == "set":
                    expire_at = self._compute_expiry(ttl, now)
                    prepared.append((OP_PUT, key, encode_value(value), expire_at))
                else:
                    prepared.append((OP_DELETE, key, b"", 0.0))

            for opcode, key, payload, expire_at in prepared:
                rec = self._wal.append(opcode, key, payload, expire_at=expire_at)
                prev = self._index.get(key)
                if opcode == OP_PUT:
                    if prev is not None:
                        self._dead_bytes += prev.record_size
                    self._index[key] = IndexEntry(
                        value_offset=rec.value_offset,
                        value_length=rec.value_length,
                        expire_at=expire_at,
                        record_size=rec.record_size,
                    )
                else:
                    if prev is not None:
                        self._dead_bytes += prev.record_size
                        del self._index[key]
                    self._tombstones += 1
                    self._dead_bytes += rec.record_size

    def compact(self) -> int:
        """Rewrite only live, non-expired entries into a fresh WAL segment.

        Returns the number of bytes reclaimed.
        """
        with self._lock:
            self._ensure_open()
            before_size = self._wal.size_bytes()
            now = self._clock()
            tmp_path = self.directory / f"{DATA_FILENAME}.compact.tmp"
            if tmp_path.exists():
                tmp_path.unlink()

            new_wal = WriteAheadLog(tmp_path, sync_on_write=False)
            new_index: dict[str, IndexEntry] = {}
            try:
                for key in sorted(self._index.keys()):
                    entry = self._index[key]
                    if self._is_expired(entry, now):
                        continue
                    raw = self._wal.read_slice(entry.value_offset, entry.value_length)
                    rec = new_wal.append(OP_PUT, key, raw, expire_at=entry.expire_at)
                    new_index[key] = IndexEntry(
                        value_offset=rec.value_offset,
                        value_length=rec.value_length,
                        expire_at=entry.expire_at,
                        record_size=rec.record_size,
                    )
                if self._sync_on_write:
                    os.fsync(new_wal._fp.fileno())
            finally:
                new_wal.close()

            # Close active file handle before replacing so Windows permits os.replace.
            self._wal.close()
            os.replace(tmp_path, self.data_path)
            self._wal = WriteAheadLog(self.data_path, sync_on_write=self._sync_on_write)
            self._index = new_index
            self._tombstones = 0
            self._dead_bytes = 0
            after_size = self._wal.size_bytes()
            return max(0, before_size - after_size)

    def snapshot(self, dest_path: str | Path) -> Path:
        """Write a consistent point-in-time copy of the live WAL to `dest_path`."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._ensure_open()
            self._wal._fp.flush()
            shutil.copy2(self.data_path, dest)
        return dest

    @classmethod
    def restore(
        cls,
        snapshot_path: str | Path,
        target_dir: str | Path,
        *,
        sync_on_write: bool = True,
        clock: Callable[[], float] | None = None,
    ) -> "MiniKV":
        """Restore a snapshot file into `target_dir` and return an open engine."""
        src = Path(snapshot_path)
        if not src.exists():
            raise FileNotFoundError(f"Snapshot file not found: {src}")
        target = Path(target_dir)
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target / DATA_FILENAME)
        return cls(target, sync_on_write=sync_on_write, clock=clock)

    def stats(self) -> EngineStats:
        with self._lock:
            self._ensure_open()
            return EngineStats(
                live_keys=len(self._index),
                tombstones=self._tombstones,
                file_size_bytes=self._wal.size_bytes(),
                dead_bytes=self._dead_bytes,
                truncated_tail_bytes=self._wal.truncated_tail_bytes,
            )

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._wal.close()
                self._closed = True

    def __enter__(self) -> "MiniKV":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
