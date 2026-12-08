"""Canonical JSON serialization and deterministic SHA-256 digests (NFR-2)."""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import enum
import hashlib
import json
import math
from pathlib import PurePath
from typing import Any

DEFAULT_VOLATILE_KEYS: frozenset[str] = frozenset({"build_time", "generated_at", "elapsed_ms"})


def _round_float(val: float, float_decimals: int) -> float:
    if not math.isfinite(val):
        raise ValueError(f"Non-finite float cannot be canonicalized: {val!r}")
    rounded = round(val, float_decimals)
    # Normalize -0.0 to 0.0 so positive/negative near-zero values hash identically.
    return 0.0 if rounded == 0.0 else rounded


def canonicalize(
    obj: Any,
    *,
    strip_keys: frozenset[str] = DEFAULT_VOLATILE_KEYS,
    float_decimals: int = 6,
) -> Any:
    """Recursively normalize an object into sorted, rounded, volatile-key-free JSON primitives."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        return _round_float(obj, float_decimals)
    if isinstance(obj, decimal.Decimal):
        return _round_float(float(obj), float_decimals)
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    if isinstance(obj, enum.Enum):
        return canonicalize(obj.value, strip_keys=strip_keys, float_decimals=float_decimals)
    if isinstance(obj, PurePath):
        return obj.as_posix()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        raw_dict = {
            f.name: getattr(obj, f.name) for f in dataclasses.fields(obj)
        }
        return canonicalize(raw_dict, strip_keys=strip_keys, float_decimals=float_decimals)
    if isinstance(obj, dict):
        items = [
            (
                str(k),
                canonicalize(v, strip_keys=strip_keys, float_decimals=float_decimals),
            )
            for k, v in obj.items()
            if str(k) not in strip_keys
        ]
        items.sort(key=lambda kv: kv[0])
        return dict(items)
    if isinstance(obj, (list, tuple)):
        return [
            canonicalize(item, strip_keys=strip_keys, float_decimals=float_decimals)
            for item in obj
        ]
    if isinstance(obj, (set, frozenset)):
        canon_items = [
            canonicalize(item, strip_keys=strip_keys, float_decimals=float_decimals)
            for item in obj
        ]
        canon_items.sort(
            key=lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        )
        return canon_items
    raise TypeError(f"Unsupported type for canonical JSON: {type(obj).__name__}")


def canonical_json_bytes(
    obj: Any,
    *,
    strip_keys: frozenset[str] = DEFAULT_VOLATILE_KEYS,
    float_decimals: int = 6,
) -> bytes:
    """Serialize an object to deterministic UTF-8 canonical JSON bytes."""
    canon = canonicalize(obj, strip_keys=strip_keys, float_decimals=float_decimals)
    text = json.dumps(
        canon,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return text.encode("utf-8")


def canonical_sha256(
    obj: Any,
    *,
    strip_keys: frozenset[str] = DEFAULT_VOLATILE_KEYS,
    float_decimals: int = 6,
) -> str:
    """Return lowercase hex SHA-256 digest of canonical JSON bytes."""
    return hashlib.sha256(
        canonical_json_bytes(obj, strip_keys=strip_keys, float_decimals=float_decimals)
    ).hexdigest()
