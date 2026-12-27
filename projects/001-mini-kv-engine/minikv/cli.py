"""Command-line interface for inspecting and manipulating a MiniKV store."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Sequence

from .engine import MiniKV
from .errors import KeyNotFoundError


def _parse_value(raw: str, as_json: bool) -> Any:
    if as_json:
        return json.loads(raw)
    return raw


def _format_value(value: Any) -> str:
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, str):
        return value
    return json.dumps(value, indent=2, sort_keys=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="minikv", description="Embedded WAL key-value store")
    parser.add_argument("db_dir", help="Path to database directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_set = sub.add_parser("set", help="Store a key/value pair")
    p_set.add_argument("key")
    p_set.add_argument("value")
    p_set.add_argument("--json", action="store_true", help="Parse value as JSON")
    p_set.add_argument("--ttl", type=float, default=None, help="Expiry in seconds")

    p_get = sub.add_parser("get", help="Fetch a value by key")
    p_get.add_argument("key")

    p_del = sub.add_parser("del", help="Delete a key")
    p_del.add_argument("key")

    p_keys = sub.add_parser("keys", help="List live keys")
    p_keys.add_argument("--prefix", default="")

    sub.add_parser("stats", help="Print storage statistics")
    sub.add_parser("compact", help="Compact dead records and tombstones")

    p_snap = sub.add_parser("snapshot", help="Write a snapshot file")
    p_snap.add_argument("dest", help="Output snapshot path")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    with MiniKV(args.db_dir) as db:
        if args.command == "set":
            val = _parse_value(args.value, args.json)
            db.set(args.key, val, ttl=args.ttl)
            print(f"ok {args.key}")
            return 0

        if args.command == "get":
            try:
                val = db.get(args.key)
            except KeyNotFoundError:
                print(f"not found: {args.key}", file=sys.stderr)
                return 1
            print(_format_value(val))
            return 0

        if args.command == "del":
            existed = db.delete(args.key)
            print("deleted" if existed else "absent")
            return 0

        if args.command == "keys":
            for key in db.keys(prefix=args.prefix):
                print(key)
            return 0

        if args.command == "stats":
            st = db.stats()
            print(
                json.dumps(
                    {
                        "live_keys": st.live_keys,
                        "tombstones": st.tombstones,
                        "file_size_bytes": st.file_size_bytes,
                        "dead_bytes": st.dead_bytes,
                        "fragmentation_ratio": st.fragmentation_ratio,
                        "truncated_tail_bytes": st.truncated_tail_bytes,
                    },
                    indent=2,
                )
            )
            return 0

        if args.command == "compact":
            reclaimed = db.compact()
            print(f"reclaimed {reclaimed} bytes")
            return 0

        if args.command == "snapshot":
            out = db.snapshot(args.dest)
            print(f"snapshot written to {out}")
            return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
