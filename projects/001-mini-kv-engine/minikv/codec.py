"""Value encoding helpers stored on top of raw WAL byte payloads."""

from __future__ import annotations

import json
from typing import Any

TAG_BYTES = b"\x00"
TAG_STR = b"\x01"
TAG_JSON = b"\x02"


def encode_value(value: Any) -> bytes:
    """Encode bytes, str, or JSON-serializable values with a 1-byte type tag."""
    if isinstance(value, (bytes, bytearray)):
        return TAG_BYTES + bytes(value)
    if isinstance(value, str):
        return TAG_STR + value.encode("utf-8")
    payload = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return TAG_JSON + payload


def decode_value(raw: bytes) -> Any:
    """Decode a tagged payload back to its Python value."""
    if not raw:
        raise ValueError("Encoded value is empty")
    tag = raw[:1]
    body = raw[1:]
    if tag == TAG_BYTES:
        return body
    if tag == TAG_STR:
        return body.decode("utf-8")
    if tag == TAG_JSON:
        return json.loads(body.decode("utf-8"))
    raise ValueError(f"Unknown value tag: {tag!r}")
