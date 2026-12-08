"""TDD tests for canonical JSON serialization and deterministic SHA-256 hashing."""

from __future__ import annotations

import datetime
import hashlib
import json
import sys
import unittest
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class _DemoEnum(StrEnum):
    HIGH = "High"


@dataclass(frozen=True)
class _DemoRecord:
    name: str
    score: float
    build_time: str = "2026-12-08T00:00:00Z"


class TestCanonical(unittest.TestCase):
    """Verify canonicalize, canonical_json_bytes, and canonical_sha256 invariants (NFR-2)."""

    def test_default_volatile_keys_constant(self) -> None:
        from hr_insight.canonical import DEFAULT_VOLATILE_KEYS

        self.assertEqual(
            DEFAULT_VOLATILE_KEYS,
            frozenset({"build_time", "generated_at", "elapsed_ms"}),
        )

    def test_order_and_volatile_timestamps_produce_identical_bytes_and_sha256(self) -> None:
        from hr_insight.canonical import canonical_json_bytes, canonical_sha256, canonicalize

        payload_a = {
            "build_time": "2026-12-08T09:00:00Z",
            "elapsed_ms": 12.34,
            "generated_at": "2026-12-08",
            "summary": {
                "beta": 0.1 + 0.2,
                "alpha": "개발팀",
                "nested": {
                    "z": 10,
                    "a": 1.23456789,
                    "generated_at": "ignored-nested",
                },
            },
            "bands": [
                {"band": "High", "count": 18},
                {"band": "Medium", "count": 37},
            ],
        }
        payload_b = {
            "bands": [
                {"count": 18, "band": "High"},
                {"count": 37, "band": "Medium"},
            ],
            "summary": {
                "nested": {
                    "generated_at": "completely-different",
                    "a": 1.23456791,
                    "z": 10,
                },
                "alpha": "개발팀",
                "beta": 0.30000000000000004,
            },
            "generated_at": "2099-01-01",
            "elapsed_ms": 9999.99,
            "build_time": "2099-01-01T23:59:59Z",
        }

        self.assertEqual(canonicalize(payload_a), canonicalize(payload_b))
        bytes_a = canonical_json_bytes(payload_a)
        bytes_b = canonical_json_bytes(payload_b)
        self.assertEqual(bytes_a, bytes_b)
        self.assertNotIn(b"build_time", bytes_a)
        self.assertNotIn(b"generated_at", bytes_a)
        self.assertNotIn(b"elapsed_ms", bytes_a)
        # UTF-8 preserves Korean directly without \uXXXX escapes
        self.assertIn("개발팀".encode("utf-8"), bytes_a)
        # Compact separators with no extra spaces
        self.assertEqual(
            bytes_a.decode("utf-8"),
            '{"bands":[{"band":"High","count":18},{"band":"Medium","count":37}],'
            '"summary":{"alpha":"개발팀","beta":0.3,"nested":{"a":1.234568,"z":10}}}',
        )

        digest_a = canonical_sha256(payload_a)
        digest_b = canonical_sha256(payload_b)
        self.assertEqual(digest_a, digest_b)
        self.assertEqual(len(digest_a), 64)
        self.assertEqual(digest_a, hashlib.sha256(bytes_a).hexdigest())

    def test_negative_zero_rounding_and_type_preservation(self) -> None:
        from hr_insight.canonical import canonical_json_bytes, canonicalize

        obj_neg = {"zero": -1e-10, "raw_neg_zero": -0.0, "flag": True, "count": 1}
        obj_pos = {"zero": 1e-10, "raw_neg_zero": 0.0, "flag": True, "count": 1}

        self.assertEqual(canonical_json_bytes(obj_neg), canonical_json_bytes(obj_pos))
        decoded = json.loads(canonical_json_bytes(obj_neg).decode("utf-8"))
        self.assertIs(decoded["flag"], True)
        self.assertIs(type(decoded["count"]), int)
        self.assertEqual(canonical_json_bytes({"x": -0.0}), b'{"x":0.0}')
        self.assertEqual(canonicalize({"v": 3.1415926}, float_decimals=3), {"v": 3.142})

    def test_custom_strip_keys_dates_enums_and_dataclasses(self) -> None:
        from hr_insight.canonical import canonical_json_bytes

        rec = _DemoRecord(name="E001", score=0.5555556)
        obj = {
            "record": rec,
            "band": _DemoEnum.HIGH,
            "as_of": datetime.date(2026, 4, 30),
            "ts": datetime.datetime(2026, 4, 30, 12, 30, 0),
            "secret_runtime": "drop-me",
            "build_time": "keep-when-custom-strip-keys",
        }
        raw = canonical_json_bytes(obj, strip_keys=frozenset({"secret_runtime"}))
        decoded = json.loads(raw.decode("utf-8"))
        self.assertNotIn("secret_runtime", decoded)
        self.assertEqual(decoded["build_time"], "keep-when-custom-strip-keys")
        self.assertEqual(decoded["band"], "High")
        self.assertEqual(decoded["as_of"], "2026-04-30")
        self.assertEqual(decoded["ts"], "2026-04-30T12:30:00")
        self.assertEqual(
            decoded["record"],
            {"build_time": "2026-12-08T00:00:00Z", "name": "E001", "score": 0.555556},
        )

        # With default strip_keys, nested dataclass build_time IS stripped
        raw_default = canonical_json_bytes(obj)
        decoded_default = json.loads(raw_default.decode("utf-8"))
        self.assertNotIn("build_time", decoded_default)
        self.assertEqual(decoded_default["record"], {"name": "E001", "score": 0.555556})

    def test_rejects_non_finite_floats(self) -> None:
        from hr_insight.canonical import canonical_json_bytes, canonicalize

        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                canonicalize({"bad": bad})
            with self.assertRaises(ValueError):
                canonical_json_bytes({"bad": bad})


if __name__ == "__main__":
    unittest.main()
