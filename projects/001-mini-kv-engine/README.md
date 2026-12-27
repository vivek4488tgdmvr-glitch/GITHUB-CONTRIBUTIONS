# 001-mini-kv-engine

An embedded, Bitcask-style key-value store written in pure Python 3.12 (stdlib only).

Writes append to a CRC32-framed binary write-ahead log (`data.wal`). Reads seek directly to the byte offset recorded in an in-memory index, keeping RAM proportional to key metadata rather than total value size.

## Features

- Append-only binary WAL with CRC32 checksums and crash-safe trailing truncation
- Typed values (`bytes`, `str`, and JSON-serializable structures)
- Optional per-key TTL expiry with lazy eviction and compaction cleanup
- Atomic in-memory buffered `batch()` commits under a single lock
- On-disk `compact()` rewriting only live entries (closes handle before `os.replace` for Windows compatibility)
- Point-in-time `snapshot()` and `restore()`
- Prefix `keys()` and `scan()`
- Command-line utility (`python -m minikv.cli`)

## Usage

### Python API

```python
from minikv import MiniKV

with MiniKV("./mydb") as db:
    db.set("user:1", {"name": "Asha", "role": "maintainer"})
    db.set("session:abc", "active", ttl=300)
    print(db.get("user:1"))
    with db.batch() as tx:
        tx.set("counter", 42)
        tx.delete("session:abc")
    reclaimed = db.compact()
```

### CLI

Run from `projects/001-mini-kv-engine/`:

```powershell
python -m minikv.cli .\demo_db set host localhost
python -m minikv.cli .\demo_db set config '{"retries":3}' --json
python -m minikv.cli .\demo_db get host
python -m minikv.cli .\demo_db keys --prefix c
python -m minikv.cli .\demo_db stats
python -m minikv.cli .\demo_db compact
python -m minikv.cli .\demo_db snapshot .\backup.wal
```

## WAL Record Format

All integers are big-endian:

| Field | Size | Description |
| --- | --- | --- |
| `crc32` | 4 bytes | CRC32 of everything after this field |
| `op` | 1 byte | `1` = put, `2` = delete tombstone |
| `expire_at` | 8 bytes | IEEE 754 float64 epoch seconds (`0.0` = no expiry) |
| `key_len` | 4 bytes | UTF-8 key byte length |
| `val_len` | 4 bytes | Encoded value byte length |
| `key` | variable | UTF-8 key bytes |
| `value` | variable | 1-byte type tag + payload |

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

## Known Limits

- Single-file segment (no multi-segment log rotation yet).
- Keys must fit in memory because the full index lives in RAM.
- Compaction pauses writes while rewriting the active WAL.
