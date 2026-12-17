"""Tests for pre-registration schema, SHA-256 lock verification, and stdlib-only compliance."""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parents[2]
PREREG_PATH = EXP_DIR / "preregistration.json"
HASHES_PATH = EXP_DIR / "holdout-hashes.json"

sys.path.insert(0, str(EXP_DIR))
from harness.stats import canonical_sha256_file, verify_preregistration_lock  # noqa: E402


class TestStdlibOnlyScan(unittest.TestCase):
    """Ensure every Python module under experiments/hr-insight/ uses Python 3.11+ stdlib only."""

    def test_python_version_311_plus(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 11))

    def test_ast_stdlib_only_imports(self) -> None:
        py_files = sorted(EXP_DIR.rglob("*.py"))
        self.assertGreater(len(py_files), 0)
        local_roots = {"harness"}
        allowed = set(sys.stdlib_module_names) | local_roots
        violations: list[str] = []

        for py_file in py_files:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        if top not in allowed:
                            violations.append(f"{py_file}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    if node.module is not None:
                        top = node.module.split(".")[0]
                        if top not in allowed:
                            violations.append(f"{py_file}: from {node.module} import ...")

        self.assertEqual(violations, [], f"Non-stdlib imports found: {violations}")


class TestPreregistrationSchema(unittest.TestCase):
    """Validate experiments/hr-insight/preregistration.json against 02-design.md §§7, 9."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.data = json.loads(PREREG_PATH.read_text(encoding="utf-8"))

    def test_top_level_seed_cv_cap_and_budgets(self) -> None:
        self.assertEqual(self.data["seed"], 20260430)
        self.assertEqual(
            self.data["cv"],
            {"outer_folds": 5, "outer_repeats": 20, "inner_folds": 5},
        )
        self.assertEqual(self.data["max_attempts"], 12)
        self.assertEqual(self.data["riley_budget"], {"180": 2.21, "90": 1.67})

    def test_eligibility_tie_horizon_and_weights(self) -> None:
        self.assertEqual(
            self.data["eligibility_gate"],
            {
                "oof_auc_ci95_low_min": 0.50,
                "sign_stability_min_pct": 95.0,
                "m0_max_feature_energy_share": 0.70,
                "m0_min_active_loadings_gt_0_10": 3,
                "m0_min_active_fold_pct": 95.0,
            },
        )
        self.assertEqual(
            self.data["tie_rule"],
            {
                "priority": ["M1", "M0", "M2", "M3"],
                "delta_auc_min": 0.02,
                "delta_brier_max": -0.005,
                "repeat_win_rate_min": 0.70,
            },
        )
        self.assertEqual(
            self.data["horizon_rule"],
            {
                "order": [180, 90],
                "mode": "180_first_if_eligible_else_90_else_fail",
                "compare_raw_aucs": False,
            },
        )
        self.assertEqual(
            self.data["research_weights"],
            {
                "S1": 2,
                "S2a": 3,
                "S2b": 1,
                "S3": 1,
                "S4_base": 1,
                "S4_sa_bonus": 1,
                "S5": 2,
                "S6": 1,
                "S7a": 2,
                "S7b": 2,
                "S8a": 2,
                "S8b": 2,
                "S8c": 1,
            },
        )

    def test_attempts_menu_exp01_to_exp12(self) -> None:
        attempts = self.data["attempts"]
        self.assertEqual(len(attempts), 12)
        self.assertLessEqual(len(attempts), self.data["max_attempts"])
        expected_ids = [f"EXP-{i:02d}" for i in range(1, 13)]
        self.assertEqual([a["attempt_id"] for a in attempts], expected_ids)

        by_id = {a["attempt_id"]: a for a in attempts}

        # EXP-01..03: 180d M1 across the 3 NA strategies
        self.assertEqual(
            [
                (by_id[f"EXP-{i:02d}"]["horizon_days"], by_id[f"EXP-{i:02d}"]["model_family"], by_id[f"EXP-{i:02d}"]["na_strategy"])
                for i in (1, 2, 3)
            ],
            [
                (180, "M1", "unscaled"),
                (180, "M1", "applicable_normalized"),
                (180, "M1", "neutral_imputation"),
            ],
        )
        # EXP-04: 180d M0
        self.assertEqual(by_id["EXP-04"]["horizon_days"], 180)
        self.assertEqual(by_id["EXP-04"]["model_family"], "M0")
        self.assertEqual(by_id["EXP-04"]["na_strategy"], "standardized_neutral")

        # EXP-05..07: 180d M2 across 3 NA strategies
        self.assertEqual(
            [
                (by_id[f"EXP-{i:02d}"]["horizon_days"], by_id[f"EXP-{i:02d}"]["model_family"], by_id[f"EXP-{i:02d}"]["na_strategy"])
                for i in (5, 6, 7)
            ],
            [
                (180, "M2", "unscaled"),
                (180, "M2", "applicable_normalized"),
                (180, "M2", "neutral_imputation"),
            ],
        )

        # EXP-08: 180d M3 with inner-CV lambda_grid
        self.assertEqual(by_id["EXP-08"]["horizon_days"], 180)
        self.assertEqual(by_id["EXP-08"]["model_family"], "M3")
        self.assertEqual(by_id["EXP-08"]["na_strategy"], "standardized_neutral")
        self.assertEqual(by_id["EXP-08"]["lambda_grid"], [0.5, 1, 2, 4, 8, 16, 32, 64])

        # EXP-09: 90d M1
        self.assertEqual(by_id["EXP-09"]["horizon_days"], 90)
        self.assertEqual(by_id["EXP-09"]["model_family"], "M1")

        # EXP-10: 90d M0
        self.assertEqual(by_id["EXP-10"]["horizon_days"], 90)
        self.assertEqual(by_id["EXP-10"]["model_family"], "M0")
        self.assertEqual(by_id["EXP-10"]["na_strategy"], "standardized_neutral")

        # EXP-11: 90d M3
        self.assertEqual(by_id["EXP-11"]["horizon_days"], 90)
        self.assertEqual(by_id["EXP-11"]["model_family"], "M3")
        self.assertEqual(by_id["EXP-11"]["na_strategy"], "standardized_neutral")
        self.assertEqual(by_id["EXP-11"]["lambda_grid"], [0.5, 1, 2, 4, 8, 16, 32, 64])

        # EXP-01..EXP-11 exclude individual survey answers
        for i in range(1, 12):
            self.assertEqual(by_id[f"EXP-{i:02d}"]["survey_scope"], "aggregate_only")

        # EXP-12: frozen-horizon D18 opt-in identified survey variant on default winner
        exp12 = by_id["EXP-12"]
        self.assertEqual(exp12["horizon_days"], "frozen_horizon")
        self.assertEqual(exp12["survey_scope"], "identified_opt_in")
        self.assertTrue(exp12["on_default_winner"])

    def test_judgment_items_documented(self) -> None:
        items = self.data["judgment_items"]
        self.assertIsInstance(items, list)
        self.assertGreaterEqual(len(items), 8)
        for item in items:
            self.assertIn("[judgment]", item.get("rationale", ""))
        joined = " ".join(json.dumps(item, ensure_ascii=False) for item in items)
        for keyword in ("20260430", "12", "lambda", "95", "0.7", "0.02", "0.005", "0.72"):
            self.assertIn(keyword, joined)


class TestPreregistrationLockVerification(unittest.TestCase):
    """Verify SHA-256 lock matching and failure modes via verify_preregistration_lock."""

    def test_valid_lock_passes_and_tamper_fails(self) -> None:
        prereg_sha = canonical_sha256_file(PREREG_PATH)
        self.assertEqual(len(prereg_sha), 64)
        self.assertTrue(all(c in "0123456789abcdef" for c in prereg_sha))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_copy = tmp_dir / "preregistration.json"
            prereg_copy.write_bytes(PREREG_PATH.read_bytes())

            hashes_file = tmp_dir / "holdout-hashes.json"
            valid_payload = {
                "preregistration_sha256": prereg_sha,
                "holdouts": {
                    "H_realistic": "a" * 64,
                    "H_null": "b" * 64,
                    "H_shift": "c" * 64,
                },
            }
            hashes_file.write_text(json.dumps(valid_payload), encoding="utf-8")

            ok = verify_preregistration_lock(prereg_copy, hashes_file)
            self.assertTrue(ok["valid"], ok)
            self.assertEqual(ok["preregistration_sha256"], prereg_sha)
            self.assertEqual(ok["errors"], [])

            # Tamper preregistration.json
            tampered = json.loads(prereg_copy.read_text(encoding="utf-8"))
            tampered["seed"] = 999
            prereg_copy.write_text(json.dumps(tampered), encoding="utf-8")

            bad_tamper = verify_preregistration_lock(prereg_copy, hashes_file)
            self.assertFalse(bad_tamper["valid"])
            self.assertGreater(len(bad_tamper["errors"]), 0)

    def test_missing_or_malformed_hashes_file_fails(self) -> None:
        prereg_sha = canonical_sha256_file(PREREG_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            missing_hashes = tmp_dir / "missing.json"
            res_missing = verify_preregistration_lock(PREREG_PATH, missing_hashes)
            self.assertFalse(res_missing["valid"])

            # Placeholder / non-hex holdout digest must fail
            bad_hashes = tmp_dir / "holdout-hashes.json"
            bad_hashes.write_text(
                json.dumps(
                    {
                        "preregistration_sha256": prereg_sha,
                        "holdouts": {
                            "H_realistic": "TBD",
                            "H_null": "b" * 64,
                            "H_shift": "c" * 64,
                        },
                    }
                ),
                encoding="utf-8",
            )
            res_bad = verify_preregistration_lock(PREREG_PATH, bad_hashes)
            self.assertFalse(res_bad["valid"])

    def test_live_holdout_hashes_if_committed(self) -> None:
        if HASHES_PATH.exists():
            res = verify_preregistration_lock(PREREG_PATH, HASHES_PATH)
            self.assertTrue(res["valid"], res)


class TestHoldoutBriefBlindingAndSchema(unittest.TestCase):
    """Verify holdout-generator-brief.md preserves blinding and specifies canonical schema."""

    def test_brief_blinding_and_required_sheets(self) -> None:
        brief = (EXP_DIR / "holdout-generator-brief.md").read_text(encoding="utf-8")
        for forbidden_doc in (
            "scorecard-v1-research-draft.md",
            "d13-preregistration-template.md",
            "preregistration.json",
            "experiments.jsonl",
        ):
            self.assertIn(forbidden_doc, brief)
        # Must NOT leak fixture numbers, excluded section refs, or scorecard signal IDs/weights
        for leak_token in ("186", "183", "532", "S2a", "S8c", "38%", "02-design.md` §10", "2026-07-20"):
            self.assertNotIn(leak_token, brief)
        # Must contain all 15 canonical sheets and exit-label columns
        for sheet in (
            "v_employees_current",
            "hr_employees",
            "hr_compensation_history",
            "hr_promotion_reviews",
            "hr_personnel_actions",
            "hr_performance_reviews",
            "v_attendance_monthly",
            "hr_leave_requests",
            "hr_training_enrollments",
            "hr_oncall_shifts",
            "hr_surveys",
            "hr_survey_questions",
            "hr_survey_responses",
            "hr_survey_answers",
            "퇴사라벨",
        ):
            self.assertIn(sheet, brief)
        for col in (
            "employee_id",
            "left",
            "left_any_90d",
            "left_any_180d",
            "left_date",
            "left_type",
            "observed_until",
            "label_definition",
        ):
            self.assertIn(col, brief)


if __name__ == "__main__":
    unittest.main()
