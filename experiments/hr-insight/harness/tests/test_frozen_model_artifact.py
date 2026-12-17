"""Artifact verification tests for committed experiments.jsonl and scorecard-v1-frozen.json (Step 7)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = EXP_DIR.parent.parent
FROZEN_PATH = REPO_ROOT / "plugins" / "hr-insight" / "config" / "model" / "scorecard-v1-frozen.json"
LOG_PATH = EXP_DIR / "experiments.jsonl"
PREREG_PATH = EXP_DIR / "preregistration.json"
HASHES_PATH = EXP_DIR / "holdout-hashes.json"

if str(EXP_DIR) not in sys.path:
    sys.path.insert(0, str(EXP_DIR))

from harness.run_attempt import verify_experiments_log
from harness.select import verify_frozen_model
from harness.stats import verify_preregistration_lock


class TestFrozenModelArtifact(unittest.TestCase):
    def test_experiments_log_chain_and_cap(self) -> None:
        self.assertTrue(LOG_PATH.is_file(), f"Missing {LOG_PATH}")
        lock = verify_preregistration_lock(PREREG_PATH, HASHES_PATH)
        self.assertTrue(lock["valid"], f"Lock invalid: {lock['errors']}")

        entries = verify_experiments_log(LOG_PATH)
        self.assertGreater(len(entries), 0)
        self.assertLessEqual(len(entries), 12)
        for entry in entries:
            self.assertEqual(entry["preregistration_sha256"], lock["preregistration_sha256"])

    def test_frozen_model_schema_hash_and_provenance(self) -> None:
        self.assertTrue(FROZEN_PATH.is_file(), f"Missing {FROZEN_PATH}")
        frozen = verify_frozen_model(FROZEN_PATH)

        for req in (
            "version",
            "family",
            "horizon_days",
            "features",
            "na_strategy",
            "calibration_slope",
            "survey_variant",
            "research_attempt",
            "sha256",
        ):
            self.assertIn(req, frozen)

        self.assertIn(frozen["family"], ("M0", "M1", "M2", "M3"))
        self.assertIn(frozen["horizon_days"], (90, 180))
        self.assertGreater(float(frozen["calibration_slope"]), 0.0)

        # Confirm research_attempt points to a verified line in experiments.jsonl
        entries = verify_experiments_log(LOG_PATH)
        by_id = {e["attempt_id"]: e for e in entries}
        ra = frozen["research_attempt"]
        self.assertIn(ra["attempt_id"], by_id)
        self.assertEqual(ra["line_hash"], by_id[ra["attempt_id"]]["line_hash"])
        self.assertTrue(by_id[ra["attempt_id"]]["band_ordering"]["passed"])

        # If survey_variant is present, verify its provenance too
        sv = frozen.get("survey_variant")
        if sv is not None:
            sv_ra = sv["research_attempt"]
            self.assertIn(sv_ra["attempt_id"], by_id)
            self.assertEqual(sv_ra["line_hash"], by_id[sv_ra["attempt_id"]]["line_hash"])
            self.assertTrue(by_id[sv_ra["attempt_id"]]["band_ordering"]["passed"])
            self.assertEqual(sv["horizon_days"], frozen["horizon_days"])


if __name__ == "__main__":
    unittest.main()
