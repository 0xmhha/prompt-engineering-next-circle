"""TDD tests for production model gate verification, scoring, and top-driver selection."""

from __future__ import annotations

import copy
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"
FROZEN_MODEL_PATH = CONFIG_DIR / "model" / "scorecard-v1-frozen.json"
HOLDOUT_RESULT_PATH = CONFIG_DIR / "model" / "holdout-result.json"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.canonical import canonical_sha256  # noqa: E402
from hr_insight.features import FeatureResult, SIGNAL_REGISTRY, compute_features  # noqa: E402
from hr_insight.model import horizon_rate_from_annual  # noqa: E402


def _make_synthetic_cohort(n: int = 20, as_of: datetime.date = datetime.date(2026, 4, 30)) -> tuple[
    dict[str, list[dict[str, object]]],
    dict[str, str],
    FeatureResult,
]:
    employees: list[dict[str, object]] = []
    comp_rows: list[dict[str, object]] = []
    promo_rows: list[dict[str, object]] = []
    perf_rows: list[dict[str, object]] = []
    att_rows: list[dict[str, object]] = []
    action_rows: list[dict[str, object]] = []
    surveys = [{"survey_id": "SV1", "closed_at": datetime.date(2026, 3, 15)}]
    survey_questions = [
        {"survey_id": "SV1", "question_id": "Q1", "seq": 1, "dimension": "engagement", "scale": "likert5"},
        {"survey_id": "SV1", "question_id": "Q2", "seq": 2, "dimension": "manager", "scale": "likert5"},
    ]
    survey_responses: list[dict[str, object]] = []
    survey_answers: list[dict[str, object]] = []
    identifiers: dict[str, str] = {}

    for i in range(n):
        eid = f"E{i + 1:03d}"
        identifiers[eid] = f"Employee {i + 1}"
        div = "Product" if i < n // 2 else "Sales"
        team = f"{div}-A" if (i % 2 == 0) else f"{div}-B"
        tenure = 0.5 if i % 4 == 0 else (2.0 + (i % 5) * 1.5)
        rating = "A" if i % 3 == 0 else "B"
        salary = 5000.0 + i * 200.0
        employees.append(
            {
                "employee_id": eid,
                "as_of": as_of,
                "division_name": div,
                "org_unit_name": team,
                "job_family": "Eng" if div == "Product" else "Biz",
                "grade_level": "L3" if i % 2 == 0 else "L2",
                "employment_type": "정규직",
                "employment_status": "재직",
                "base_annual_krw10k": salary,
                "hire_date": as_of - datetime.timedelta(days=int(tenure * 365)),
                "tenure_years": tenure,
                "last_rating": rating,
                "annual_leave_granted": 15.0,
                "annual_leave_used": float(3 + (i % 10)),
            }
        )
        comp_rows.append(
            {
                "comp_id": f"C{i}",
                "employee_id": eid,
                "effective_from": datetime.date(2026, 1, 1),
                "recorded_at": datetime.date(2026, 1, 2),
                "base_annual_krw10k": salary,
                "band_min_krw10k": 5500.0,
                "band_max_krw10k": 8500.0,
                "change_reason": "정기인상",
                "change_pct": 1.0 if i % 2 == 0 else 6.0,
            }
        )
        if i % 3 == 0:
            promo_rows.append(
                {
                    "promotion_review_id": f"PR{i}",
                    "employee_id": eid,
                    "result": "보류" if i % 6 == 0 else "승진",
                    "decided_at": datetime.date(2026, 2, 1),
                }
            )
        perf_rows.append(
            {
                "review_id": f"R1_{i}",
                "cycle_id": "2025-H1",
                "employee_id": eid,
                "status": "확정",
                "final_rating": "S",
                "finalized_at": datetime.date(2025, 7, 15),
            }
        )
        perf_rows.append(
            {
                "review_id": f"R2_{i}",
                "cycle_id": "2025-H2",
                "employee_id": eid,
                "status": "확정",
                "final_rating": "B" if i % 5 == 0 else "S",
                "finalized_at": datetime.date(2026, 1, 15),
            }
        )
        for m_offset in range(6):
            month_num = 11 + m_offset
            year = 2025 if month_num <= 12 else 2026
            m_norm = month_num if month_num <= 12 else month_num - 12
            ot = 30.0 if (i % 3 == 1 and m_offset >= 3) else 10.0
            att_rows.append(
                {
                    "employee_id": eid,
                    "pay_month": f"{year:04d}-{m_norm:02d}",
                    "absent_days": 1.0 if (i % 5 == 1 and m_offset >= 3) else 0.0,
                    "overtime_hours": ot,
                }
            )
        rid = f"RESP{i}"
        survey_responses.append(
            {
                "response_id": rid,
                "survey_id": "SV1",
                "employee_id": eid,
                "status": "complete",
            }
        )
        survey_answers.append(
            {
                "answer_id": f"A1_{i}",
                "response_id": rid,
                "question_id": "Q1",
                "employee_id": eid,
                "value": 1.0 if i < 4 else 4.0,
            }
        )
        survey_answers.append(
            {
                "answer_id": f"A2_{i}",
                "response_id": rid,
                "question_id": "Q2",
                "employee_id": eid,
                "value": 1.0 if i < 4 else 4.0,
            }
        )

    action_rows.append(
        {
            "action_id": "ACT1",
            "employee_id": "E001",
            "effective_date": datetime.date(2025, 11, 1),
            "action_type": "팀장변경",
            "description": "Product-A 팀장변경",
        }
    )

    active_tables: dict[str, list[dict[str, object]]] = {
        "employees_current": employees,
        "compensation": comp_rows,
        "promotion_reviews": promo_rows,
        "performance_reviews": perf_rows,
        "attendance_monthly": att_rows,
        "personnel_actions": action_rows,
        "surveys": surveys,
        "survey_questions": survey_questions,
        "survey_responses": survey_responses,
        "survey_answers": survey_answers,
    }
    feat = compute_features(active_tables, as_of, survey_identified=True)
    return active_tables, identifiers, feat


def _write_frozen_with_sha(path: Path, spec: dict[str, object]) -> dict[str, object]:
    payload = {k: v for k, v in spec.items() if k != "sha256"}
    payload["sha256"] = canonical_sha256(payload)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


class TestModelProductionLayer(unittest.TestCase):
    """TDD tests for production model gating, fallback enforcement, and scoring."""

    def test_load_and_verify_real_artifacts_default_and_survey_variant(self) -> None:
        from hr_insight.model import ModelGateState, load_and_verify_model_gate

        gate_default = load_and_verify_model_gate(
            FROZEN_MODEL_PATH,
            HOLDOUT_RESULT_PATH,
            dev_mode=False,
            survey_identified=False,
        )
        self.assertIsInstance(gate_default, ModelGateState)
        self.assertEqual(gate_default.mode, "full")
        self.assertEqual(gate_default.holdout_status, "passed")
        self.assertFalse(gate_default.survey_variant_active)
        self.assertFalse(gate_default.not_validated_banner)
        self.assertIsNotNone(gate_default.active_spec)
        self.assertEqual(gate_default.active_spec["features"]["ids"], gate_default.model_spec["features"]["ids"])
        self.assertTrue(gate_default.notices)

        gate_survey = load_and_verify_model_gate(
            FROZEN_MODEL_PATH,
            HOLDOUT_RESULT_PATH,
            dev_mode=False,
            survey_identified=True,
        )
        self.assertEqual(gate_survey.mode, "full")
        self.assertEqual(gate_survey.holdout_status, "passed")
        self.assertTrue(gate_survey.survey_variant_active)
        self.assertFalse(gate_survey.not_validated_banner)
        self.assertIn("S8a", gate_survey.active_spec["features"]["ids"])

    def test_tampered_or_mismatched_hashes_fail_closed(self) -> None:
        from hr_insight.model import ModelVerificationError, load_and_verify_model_gate

        frozen = json.loads(FROZEN_MODEL_PATH.read_text(encoding="utf-8"))
        result = json.loads(HOLDOUT_RESULT_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # 1. Missing model file
            with self.assertRaises(ModelVerificationError):
                load_and_verify_model_gate(tdir / "missing.json", HOLDOUT_RESULT_PATH)

            # 2. Tampered model payload without updating sha256
            tampered_model = copy.deepcopy(frozen)
            tampered_model["calibration_slope"] = 9.99
            m_path = tdir / "tampered.json"
            m_path.write_text(json.dumps(tampered_model), encoding="utf-8")
            with self.assertRaises(ModelVerificationError):
                load_and_verify_model_gate(m_path, HOLDOUT_RESULT_PATH)

            # 3. Valid model, mismatched holdout-result model_sha256
            bad_res = copy.deepcopy(result)
            bad_res["model_sha256"] = "0" * 64
            r_path = tdir / "bad_result.json"
            r_path.write_text(json.dumps(bad_res), encoding="utf-8")
            with self.assertRaises(ModelVerificationError):
                load_and_verify_model_gate(FROZEN_MODEL_PATH, r_path)

    def test_missing_holdout_result_requires_dev_mode_and_sets_banner(self) -> None:
        from hr_insight.model import (
            ModelDevModeRequiredError,
            load_and_verify_model_gate,
        )

        with self.assertRaises(ModelDevModeRequiredError):
            load_and_verify_model_gate(FROZEN_MODEL_PATH, result_path=None, dev_mode=False)

        with tempfile.TemporaryDirectory() as tmp:
            missing_res = Path(tmp) / "nonexistent.json"
            with self.assertRaises(ModelDevModeRequiredError):
                load_and_verify_model_gate(FROZEN_MODEL_PATH, result_path=missing_res, dev_mode=False)

            gate_dev = load_and_verify_model_gate(
                FROZEN_MODEL_PATH,
                result_path=missing_res,
                dev_mode=True,
                survey_identified=True,
            )
            self.assertEqual(gate_dev.mode, "dev")
            self.assertEqual(gate_dev.holdout_status, "unvalidated")
            self.assertTrue(gate_dev.not_validated_banner)
            self.assertFalse(gate_dev.survey_variant_active)
            self.assertIsNotNone(gate_dev.active_spec)
            self.assertEqual(
                gate_dev.active_spec["features"]["ids"],
                gate_dev.model_spec["features"]["ids"],
            )
            self.assertTrue(gate_dev.notices)

    def test_failed_holdout_or_halt_release_enters_fallback_and_blocks_scoring(self) -> None:
        from hr_insight.model import load_and_verify_model_gate, score_production_cohort

        result = json.loads(HOLDOUT_RESULT_PATH.read_text(encoding="utf-8"))
        active_tables, identifiers, feat = _make_synthetic_cohort(n=12)

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # status == "failed"
            failed_res = copy.deepcopy(result)
            failed_res["status"] = "failed"
            failed_path = tdir / "failed.json"
            failed_path.write_text(json.dumps(failed_res), encoding="utf-8")

            gate_fb = load_and_verify_model_gate(
                FROZEN_MODEL_PATH,
                failed_path,
                survey_identified=True,
            )
            self.assertEqual(gate_fb.mode, "fallback")
            self.assertEqual(gate_fb.holdout_status, "failed")
            self.assertIsNone(gate_fb.active_spec)
            self.assertFalse(gate_fb.survey_variant_active)
            with self.assertRaises(RuntimeError):
                score_production_cohort(
                    feat,
                    gate_fb,
                    annual_rate=0.12,
                    identifiers_by_id=identifiers,
                    active_tables=active_tables,
                )

            # halt_release == True even when status == "passed"
            halted_res = copy.deepcopy(result)
            halted_res["status"] = "passed"
            halted_res["halt_release"] = True
            halted_path = tdir / "halted.json"
            halted_path.write_text(json.dumps(halted_res), encoding="utf-8")

            gate_halted = load_and_verify_model_gate(FROZEN_MODEL_PATH, halted_path)
            self.assertEqual(gate_halted.mode, "fallback")
            self.assertIsNone(gate_halted.active_spec)
            with self.assertRaises(RuntimeError):
                score_production_cohort(
                    feat,
                    gate_halted,
                    annual_rate=0.12,
                    identifiers_by_id=identifiers,
                    active_tables=active_tables,
                )

    def test_survey_variant_requires_recorded_passed_variant_status(self) -> None:
        from hr_insight.model import load_and_verify_model_gate

        result = json.loads(HOLDOUT_RESULT_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # Case 1: result["survey_variant"] missing -> default model + notice
            no_sv_res = copy.deepcopy(result)
            no_sv_res["survey_variant"] = None
            p1 = tdir / "no_sv.json"
            p1.write_text(json.dumps(no_sv_res), encoding="utf-8")
            g1 = load_and_verify_model_gate(FROZEN_MODEL_PATH, p1, survey_identified=True)
            self.assertEqual(g1.mode, "full")
            self.assertFalse(g1.survey_variant_active)
            self.assertTrue(g1.notices)

            # Case 2: variant_status == "failed" -> default model (D18: overall mode stays full)
            fail_sv_res = copy.deepcopy(result)
            fail_sv_res["survey_variant"]["variant_status"] = "failed"
            p2 = tdir / "fail_sv.json"
            p2.write_text(json.dumps(fail_sv_res), encoding="utf-8")
            g2 = load_and_verify_model_gate(FROZEN_MODEL_PATH, p2, survey_identified=True)
            self.assertEqual(g2.mode, "full")
            self.assertFalse(g2.survey_variant_active)
            self.assertNotIn("S8a", g2.active_spec["features"]["ids"])
            self.assertTrue(g2.notices)

    def test_score_production_cohort_m0_calibration_bands_and_determinism(self) -> None:
        from hr_insight.model import (
            ProductionScoreResult,
            load_and_verify_model_gate,
            score_production_cohort,
        )

        active_tables, identifiers, feat = _make_synthetic_cohort(n=20)
        gate = load_and_verify_model_gate(
            FROZEN_MODEL_PATH,
            HOLDOUT_RESULT_PATH,
            survey_identified=False,
        )
        res1 = score_production_cohort(
            feat,
            gate,
            annual_rate=0.14,
            identifiers_by_id=identifiers,
            active_tables=active_tables,
        )
        res2 = score_production_cohort(
            feat,
            gate,
            annual_rate=0.14,
            identifiers_by_id=identifiers,
            active_tables=active_tables,
        )
        self.assertIsInstance(res1, ProductionScoreResult)
        self.assertEqual(res1.model_family, "M0")
        self.assertEqual(res1.horizon_days, 180)
        self.assertIsNotNone(res1.m0_diagnostics)
        self.assertEqual(len(res1.employee_records), 20)

        expected_target = horizon_rate_from_annual(0.14, 180)
        self.assertAlmostEqual(res1.horizon_target_rate, expected_target, places=12)
        mean_p = sum(r["prob"] for r in res1.employee_records) / len(res1.employee_records)
        self.assertLess(abs(mean_p - expected_target), 1e-9)

        for rec in res1.employee_records:
            self.assertEqual(
                set(rec.keys()),
                {
                    "employee_id",
                    "name",
                    "division_name",
                    "org_unit_name",
                    "band",
                    "prob",
                    "prob_bucket",
                    "score",
                    "drivers",
                    "signal_coverage",
                },
            )
            self.assertNotIn(".", rec["prob_bucket"])
            self.assertIn("%", rec["prob_bucket"])
            self.assertLessEqual(len(rec["drivers"]), 3)
            for drv in rec["drivers"]:
                self.assertGreater(drv["contribution"], 0.0)
                self.assertEqual(drv["action_id"], drv["signal_id"])
                self.assertIn(drv["kind"], ("actionable", "context"))
                self.assertIn("actual_value", drv)
                self.assertIn("event_date", drv)

        # Deterministic across runs
        self.assertEqual(
            canonical_sha256(res1.employee_records),
            canonical_sha256(res2.employee_records),
        )

    def test_driver_tie_breaking_strictly_follows_signal_registry_order(self) -> None:
        from hr_insight.model import load_and_verify_model_gate, score_production_cohort

        as_of = datetime.date(2026, 4, 30)
        # Construct an M1 frozen model where S1, S3, S5, S7b have equal weight 2.0
        # so equal fired signals tie exactly and MUST break by SIGNAL_REGISTRY order.
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            m1_spec = _write_frozen_with_sha(
                tdir / "m1.json",
                {
                    "version": "scorecard-test-m1",
                    "family": "M1",
                    "horizon_days": 180,
                    "features": {
                        "ids": ["S1", "S2a", "S2b", "S3", "S4", "S5", "S6", "S7a", "S7b"],
                        "directions": {s.id: 1 for s in SIGNAL_REGISTRY[:9]},
                        "weights": {
                            "S1": 2.0,
                            "S2a": 3.0,
                            "S2b": 1.0,
                            "S3": 2.0,
                            "S4": 2.0,
                            "S5": 2.0,
                            "S6": 1.0,
                            "S7a": 2.0,
                            "S7b": 2.0,
                        },
                        "research_weights": {
                            "S1": 2.0,
                            "S2a": 3.0,
                            "S2b": 1.0,
                            "S3": 1.0,
                            "S4": 2.0,
                            "S5": 2.0,
                            "S6": 1.0,
                            "S7a": 2.0,
                            "S7b": 2.0,
                        },
                    },
                    "na_strategy": "unscaled",
                    "calibration_slope": 0.5,
                    "research_attempt": {"attempt_id": "EXP-01", "line_hash": "a" * 64},
                    "survey_variant": None,
                },
            )
            res_obj = {
                "model_sha256": m1_spec["sha256"],
                "status": "passed",
                "halt_release": False,
                "survey_variant": None,
            }
            r_path = tdir / "res.json"
            r_path.write_text(json.dumps(res_obj), encoding="utf-8")

            gate = load_and_verify_model_gate(tdir / "m1.json", r_path)

            # Build FeatureResult where E001 fires S1, S3, S5, S7b with equal weight 2.0
            emp_ids = tuple(f"E{i:03d}" for i in range(1, 11))
            rows = {}
            details = {}
            coverage = {}
            active_emps = []
            identifiers = {}
            for idx, eid in enumerate(emp_ids):
                identifiers[eid] = f"Person {idx}"
                active_emps.append(
                    {
                        "employee_id": eid,
                        "division_name": "Div1",
                        "org_unit_name": "Team1",
                    }
                )
                if eid == "E001":
                    rows[eid] = {
                        "S1": 1.0,
                        "S2a": 0.0,
                        "S2b": 0.0,
                        "S3": 1.0,
                        "S4": 0.0,
                        "S5": 1.0,
                        "S6": 0.0,
                        "S7a": 0.0,
                        "S7b": 1.0,
                    }
                    details[eid] = {
                        "S1": {"eligible": True, "fired": True, "actual_value": 0.4, "event_date": "2025-12-01", "points": 2.0},
                        "S3": {"eligible": True, "fired": True, "actual_value": "S->A", "event_date": "2026-01-15", "points": 1.0},
                        "S5": {"eligible": True, "fired": True, "actual_value": {"trailing_days": 3}, "event_date": "2026-04", "points": 2.0},
                        "S7b": {"eligible": True, "fired": True, "actual_value": {"lead_changes_12m": 1}, "event_date": "2025-11-01", "points": 2.0},
                    }
                else:
                    rows[eid] = {k: 0.0 for k in m1_spec["features"]["ids"]}
                    details[eid] = {
                        k: {"eligible": True, "fired": False, "actual_value": 0, "event_date": None, "points": 0.0}
                        for k in m1_spec["features"]["ids"]
                    }
                coverage[eid] = {"applicable_signals": tuple(m1_spec["features"]["ids"]), "applicable_max_points": 15, "skipped_signals": ()}

            feat = FeatureResult(
                employee_ids=emp_ids,
                rows=rows,
                details=details,
                signal_coverage=coverage,
                dataset_skipped_signals=(),
                legal_context={eid: {} for eid in emp_ids},
                fitted_params={},
            )
            out = score_production_cohort(
                feat,
                gate,
                annual_rate=0.10,
                identifiers_by_id=identifiers,
                active_tables={"employees_current": active_emps},
            )
            rec1 = out.employee_records[0]
            self.assertEqual([d["signal_id"] for d in rec1["drivers"]], ["S1", "S3", "S5"])
            self.assertEqual([d["kind"] for d in rec1["drivers"]], ["context", "actionable", "actionable"])
            self.assertEqual(rec1["drivers"][0]["event_date"], "2025-12-01")
            self.assertEqual(out.employee_records[1]["drivers"], [])

    def test_score_production_cohort_m2_and_m3_families(self) -> None:
        from hr_insight.model import load_and_verify_model_gate, score_production_cohort

        active_tables, identifiers, feat = _make_synthetic_cohort(n=20)
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)

            # M2 with m2_groups
            m2_spec = _write_frozen_with_sha(
                tdir / "m2.json",
                {
                    "version": "scorecard-test-m2",
                    "family": "M2",
                    "horizon_days": 180,
                    "features": {
                        "ids": ["S1", "S2a", "S2b", "S3", "S4", "S5", "S6"],
                        "weights": {"pay_career": 0.6, "behavior_context": 0.4},
                        "research_weights": {
                            "S1": 2.0, "S2a": 3.0, "S2b": 1.0,
                            "S3": 1.0, "S4": 2.0, "S5": 2.0, "S6": 1.0,
                        },
                        "m2_groups": {
                            "pay_career": ["S2a", "S2b", "S4"],
                            "behavior_context": ["S1", "S3", "S5", "S6"],
                        },
                    },
                    "na_strategy": "applicable_normalized",
                    "calibration_slope": 0.8,
                    "research_attempt": {"attempt_id": "EXP-06", "line_hash": "b" * 64},
                    "survey_variant": None,
                },
            )
            r_m2 = tdir / "res_m2.json"
            r_m2.write_text(json.dumps({"model_sha256": m2_spec["sha256"], "status": "passed", "halt_release": False}))
            gate_m2 = load_and_verify_model_gate(tdir / "m2.json", r_m2)
            out_m2 = score_production_cohort(feat, gate_m2, annual_rate=0.12, identifiers_by_id=identifiers, active_tables=active_tables)
            self.assertEqual(out_m2.model_family, "M2")
            self.assertIsNone(out_m2.m0_diagnostics)
            mean_p_m2 = sum(r["prob"] for r in out_m2.employee_records) / 20.0
            self.assertLess(abs(mean_p_m2 - out_m2.horizon_target_rate), 1e-9)

            # M3 with standardized_neutral
            m3_spec = _write_frozen_with_sha(
                tdir / "m3.json",
                {
                    "version": "scorecard-test-m3",
                    "family": "M3",
                    "horizon_days": 90,
                    "features": {
                        "ids": ["S1", "S2a", "S2b", "S3", "S4"],
                        "weights": {"S1": 0.4, "S2a": 0.7, "S2b": 0.3, "S3": 0.2, "S4": 0.5},
                        "standardization": {
                            "means": {"S1": 0.2, "S2a": 0.1, "S2b": 0.2, "S3": 0.2, "S4": 0.1},
                            "stds": {"S1": 0.4, "S2a": 0.3, "S2b": 0.4, "S3": 0.4, "S4": 0.3},
                        },
                    },
                    "na_strategy": "standardized_neutral",
                    "calibration_slope": 0.9,
                    "research_attempt": {"attempt_id": "EXP-09", "line_hash": "c" * 64},
                    "survey_variant": None,
                },
            )
            r_m3 = tdir / "res_m3.json"
            r_m3.write_text(json.dumps({"model_sha256": m3_spec["sha256"], "status": "passed", "halt_release": False}))
            gate_m3 = load_and_verify_model_gate(tdir / "m3.json", r_m3)
            out_m3 = score_production_cohort(feat, gate_m3, annual_rate=0.12, identifiers_by_id=identifiers, active_tables=active_tables)
            self.assertEqual(out_m3.model_family, "M3")
            self.assertEqual(out_m3.horizon_days, 90)
            mean_p_m3 = sum(r["prob"] for r in out_m3.employee_records) / 20.0
            self.assertLess(abs(mean_p_m3 - out_m3.horizon_target_rate), 1e-9)


if __name__ == "__main__":
    unittest.main()
