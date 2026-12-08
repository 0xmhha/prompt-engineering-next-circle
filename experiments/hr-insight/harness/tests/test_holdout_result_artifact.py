"""Artifact verification tests for committed holdout-result.json and published holdout/ (Step 9)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = EXP_DIR.parent.parent
FROZEN_PATH = REPO_ROOT / "plugins" / "hr-insight" / "config" / "model" / "scorecard-v1-frozen.json"
RESULT_PATH = REPO_ROOT / "plugins" / "hr-insight" / "config" / "model" / "holdout-result.json"
HASHES_PATH = EXP_DIR / "holdout-hashes.json"
HOLDOUT_DIR = EXP_DIR / "holdout"

if str(EXP_DIR) not in sys.path:
    sys.path.insert(0, str(EXP_DIR))

from harness.select import verify_frozen_model


class TestHoldoutResultArtifact(unittest.TestCase):
    def test_holdout_result_matches_frozen_model_and_hashes(self) -> None:
        self.assertTrue(RESULT_PATH.is_file(), f"Missing {RESULT_PATH}")
        frozen = verify_frozen_model(FROZEN_PATH)
        hashes = json.loads(HASHES_PATH.read_text(encoding="utf-8"))
        res = json.loads(RESULT_PATH.read_text(encoding="utf-8"))

        self.assertEqual(res["model_sha256"], frozen["sha256"])
        self.assertEqual(res["horizon_days"], frozen["horizon_days"])
        self.assertIn(res["status"], ("passed", "failed"))
        self.assertFalse(res["halt_release"])
        self.assertEqual(res["safety_violations"], [])
        self.assertEqual(res["holdout_hashes"], hashes["holdouts"])

        # Acceptance 2 fields
        real = res["realistic"]
        self.assertGreater(real["n_pos"], 0)
        self.assertGreater(real["n_scored"], 0)
        if res["status"] == "passed":
            self.assertGreater(real["ci_low"], 0.50)
        else:
            self.assertLessEqual(real["ci_low"], 0.50)
        self.assertIn("naive_baselines", res)
        self.assertIn("S1", res["naive_baselines"])
        self.assertIn("band_ordering", res)
        self.assertTrue(res["band_ordering"]["passed"])

        # Acceptance 3 controls
        h_null = res["controls"]["h_null"]
        self.assertTrue(h_null["passed"])
        self.assertLessEqual(h_null["ci_low"], 0.50)

        h_shift = res["controls"]["h_shift"]
        self.assertIn("auc", h_shift)
        self.assertIn("ci_low", h_shift)
        self.assertIn("delta_auc_vs_realistic", h_shift)

        # Optional D18 survey_variant reported separately
        if frozen.get("survey_variant") is not None:
            self.assertIsNotNone(res.get("survey_variant"))
            self.assertIn(res["survey_variant"]["variant_status"], ("passed", "failed"))

    def test_holdout_generator_published_without_workbooks(self) -> None:
        self.assertTrue((HOLDOUT_DIR / "gen.py").is_file())
        self.assertEqual(list(HOLDOUT_DIR.rglob("*.xlsx")), [])


if __name__ == "__main__":
    unittest.main()
