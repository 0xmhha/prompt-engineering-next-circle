"""TDD tests for fairness.py (FR-13, FR-40) and summary.py (FR-44, D32 489cf8b)."""

from __future__ import annotations

import datetime
import json
import math
import sys
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.canonical import canonical_json_bytes, canonical_sha256  # noqa: E402
from hr_insight.model import ModelGateState  # noqa: E402
from test_aggregate import _build_full_pipeline_inputs  # noqa: E402


def _make_fairness_inputs(
    *,
    as_of: datetime.date = datetime.date(2026, 4, 30),
    include_small_nationality: bool = False,
    zero_rate_ref: bool = False,
    zero_rate_nonref: bool = False,
) -> tuple[dict[str, list[dict[str, object]]], list[str], dict[str, str]]:
    """Build synthetic audit tables with 30 active employees covering all 6 FR-13 attributes."""
    active_ids = [f"EMP_{i:03d}" for i in range(1, 31)]
    employees_audit: list[dict[str, object]] = []
    sick_rows: list[dict[str, object]] = []
    health_leave_rows: list[dict[str, object]] = []
    band_by_id: dict[str, str] = {}

    for idx, eid in enumerate(active_ids):
        # sex: 20 M (ref), 10 F
        sex = "M" if idx < 20 else "F"
        # age / birth_date -> 15 in 30-34, 15 in 35-39
        birth = datetime.date(1993, 1, 1) if idx < 15 else datetime.date(1988, 1, 1)
        # nationality: either 25 KR / 5 US, or 26 KR / 4 US (<5)
        if include_small_nationality:
            nat = "US" if idx >= 26 else "KR"
        else:
            nat = "US" if idx >= 25 else "KR"
        # marital_status: 18 married, 12 single
        marital = "기혼" if idx < 18 else "미혼"
        # residence_district -> generalize_region -> 20 서울, 10 경기
        res = "서울특별시 강남구" if idx < 20 else "경기도 성남시"

        employees_audit.append(
            {
                "employee_id": eid,
                "sex": sex,
                "birth_date": birth,
                "nationality": nat,
                "marital_status": marital,
                "residence_district": res,
            }
        )

        # health_leave_12m: 10 yes (5 via health_leave_requests <=12m, 5 via sick_days > 0 <=12m)
        if idx < 5:
            health_leave_rows.append(
                {
                    "request_id": f"HL_{idx}",
                    "employee_id": eid,
                    "leave_type": "병가",
                    "start_date": datetime.date(2026, 2, 1),
                    "requested_at": datetime.date(2026, 1, 28),
                    "status": "승인",
                }
            )
        elif idx < 10:
            sick_rows.append(
                {
                    "employee_id": eid,
                    "pay_month": "2026-03",
                    "sick_days": 2.0,
                }
            )
        else:
            # Older than 12m or 0 sick_days -> must classify as "no"
            health_leave_rows.append(
                {
                    "request_id": f"HL_OLD_{idx}",
                    "employee_id": eid,
                    "leave_type": "병가",
                    "start_date": datetime.date(2024, 1, 10),
                    "requested_at": datetime.date(2024, 1, 5),
                    "status": "승인",
                }
            )
            sick_rows.append(
                {
                    "employee_id": eid,
                    "pay_month": "2026-03",
                    "sick_days": 0.0,
                }
            )

        # High band assignment
        if zero_rate_ref:
            # M (ref, idx < 20) has 0 High; F (idx >= 20) has 2 High
            band_by_id[eid] = "High" if idx in (20, 21) else "Low"
        elif zero_rate_nonref:
            # M (ref, idx < 20) has 2 High; F (idx >= 20) has 0 High
            band_by_id[eid] = "High" if idx in (0, 1) else "Low"
        else:
            # M (ref, idx < 20): 2/20 = 10%; F (idx >= 20): 3/10 = 30% -> ratio 3.0 stigma_risk
            # For marital: 기혼 (0..17, n=18): 2/18; 미혼 (18..29, n=12): 3/12
            # For residence: 서울 (0..19): 2/20 = 10%; 경기 (20..29): 3/10 = 30%
            # For health_leave_12m: no (10..29, n=20): 3/20 = 15%; yes (0..9, n=10): 2/10 = 20%
            band_by_id[eid] = "High" if idx in (0, 1, 20, 21, 22) else "Low"

    audit_tables = {
        "employees": employees_audit,
        "attendance_sick_days": sick_rows,
        "health_leave_requests": health_leave_rows,
    }
    return audit_tables, active_ids, band_by_id


class TestFairnessAndSummary(unittest.TestCase):
    """TDD tests for FR-40 fairness audit and FR-44 / D32 safe summary."""

    def test_fairness_audit_all_six_attributes_and_directions(self) -> None:
        from hr_insight.fairness import run_fairness_audit

        as_of = datetime.date(2026, 4, 30)
        audit_tables, active_ids, band_by_id = _make_fairness_inputs(as_of=as_of)
        report = run_fairness_audit(
            audit_tables,
            active_ids,
            band_by_id,
            as_of=as_of,
            k=5,
        )
        attrs = report["attributes"]
        self.assertEqual(
            set(attrs.keys()),
            {"sex", "age_band", "nationality", "marital_status", "residence_region", "health_leave_12m"},
        )

        # Check sex: M is ref (20, High=2, rate=0.10), F is 10, High=3, rate=0.30 -> ratio=3.0 stigma_risk
        sex_attr = attrs["sex"]
        self.assertFalse(sex_attr["suppressed"])
        self.assertEqual(sex_attr["reference_group"], "M")
        self.assertEqual(sex_attr["groups"]["M"]["n"], 20)
        self.assertEqual(sex_attr["groups"]["F"]["n"], 10)
        self.assertAlmostEqual(sex_attr["groups"]["F"]["ratio"], 3.0, places=6)
        self.assertEqual(sex_attr["groups"]["F"]["direction"], "stigma_risk")
        self.assertLessEqual(sex_attr["groups"]["F"]["ratio_ci_low"], 3.0)
        self.assertGreaterEqual(sex_attr["groups"]["F"]["ratio_ci_high"], 3.0)
        self.assertLess(sex_attr["groups"]["F"]["rate_ci_low"], 0.30)
        self.assertGreater(sex_attr["groups"]["F"]["rate_ci_high"], 0.30)

        # Check age_band generalized via pii_masker.generalizers.generalize_age_band
        age_groups = attrs["age_band"]["groups"]
        self.assertIn("30-34", age_groups)
        self.assertIn("35-39", age_groups)

        # Check residence_region generalized to region level (서울, 경기)
        reg_groups = attrs["residence_region"]["groups"]
        self.assertEqual(set(reg_groups.keys()), {"서울", "경기"})

        # Check health_leave_12m: 10 yes, 20 no
        hl_groups = attrs["health_leave_12m"]["groups"]
        self.assertEqual(hl_groups["yes"]["n"], 10)
        self.assertEqual(hl_groups["no"]["n"], 20)
        self.assertEqual(attrs["health_leave_12m"]["reference_group"], "no")

    def test_fairness_whole_attribute_suppression_when_any_subgroup_below_k(self) -> None:
        from hr_insight.fairness import run_fairness_audit

        as_of = datetime.date(2026, 4, 30)
        audit_tables, active_ids, band_by_id = _make_fairness_inputs(
            as_of=as_of,
            include_small_nationality=True,
        )
        report = run_fairness_audit(
            audit_tables,
            active_ids,
            band_by_id,
            as_of=as_of,
            k=5,
            suppress_small_groups=True,
        )
        nat = report["attributes"]["nationality"]
        self.assertTrue(nat["suppressed"])
        self.assertIsNone(nat["groups"])
        # Zero counts leaked in serialized nationality section
        nat_json = json.dumps(nat)
        self.assertNotIn("26", nat_json)
        self.assertNotIn("US", nat_json)
        self.assertNotIn("KR", nat_json)

        # D33 default (suppress_small_groups=False): exposes all groups with small_sample_caution flag
        report_open = run_fairness_audit(
            audit_tables,
            active_ids,
            band_by_id,
            as_of=as_of,
            k=5,
        )
        nat_open = report_open["attributes"]["nationality"]
        self.assertFalse(nat_open["suppressed"])
        self.assertTrue(nat_open["groups"]["US"]["small_sample_caution"])
        self.assertFalse(nat_open["groups"]["KR"]["small_sample_caution"])

        # Single-group attribute -> also suppressed with groups=None
        single_audit = {
            "employees": [{"employee_id": eid, "sex": "M"} for eid in active_ids],
            "attendance_sick_days": [],
            "health_leave_requests": [],
        }
        single_rep = run_fairness_audit(single_audit, active_ids, band_by_id, as_of=as_of, k=5)
        self.assertTrue(single_rep["attributes"]["sex"]["suppressed"])
        self.assertIsNone(single_rep["attributes"]["sex"]["groups"])

    def test_fairness_zero_rates_safe_and_canonical_finite(self) -> None:
        from hr_insight.fairness import run_fairness_audit

        as_of = datetime.date(2026, 4, 30)

        # 1. Non-reference rate == 0 -> missed_support_risk, finite CIs
        at_nr, ids_nr, band_nr = _make_fairness_inputs(as_of=as_of, zero_rate_nonref=True)
        rep_nr = run_fairness_audit(at_nr, ids_nr, band_nr, as_of=as_of, k=5)
        f_nr = rep_nr["attributes"]["sex"]["groups"]["F"]
        self.assertEqual(f_nr["ratio"], 0.0)
        self.assertEqual(f_nr["direction"], "missed_support_risk")
        self.assertEqual(f_nr["ratio_ci_low"], 0.0)
        self.assertTrue(math.isfinite(f_nr["ratio_ci_high"]) and f_nr["ratio_ci_high"] > 0.0)
        canonical_json_bytes(rep_nr)

        # 2. Reference rate == 0 -> no ZeroDivisionError, no inf/nan, parity vs stigma_risk
        at_r, ids_r, band_r = _make_fairness_inputs(as_of=as_of, zero_rate_ref=True)
        rep_r = run_fairness_audit(at_r, ids_r, band_r, as_of=as_of, k=5)
        f_r = rep_r["attributes"]["sex"]["groups"]["F"]
        self.assertEqual(f_r["direction"], "stigma_risk")
        self.assertIsNone(f_r["ratio"])
        canonical_json_bytes(rep_r)

        # 3. Both 0 -> parity
        all_low = {eid: "Low" for eid in ids_r}
        rep_z = run_fairness_audit(at_r, ids_r, all_low, as_of=as_of, k=5)
        f_z = rep_z["attributes"]["sex"]["groups"]["F"]
        self.assertEqual(f_z["ratio"], 1.0)
        self.assertEqual(f_z["direction"], "parity")
        canonical_json_bytes(rep_z)

    def test_build_safe_summary_full_and_fallback_excludes_cost_and_pii(self) -> None:
        from hr_insight.aggregate import compute_aggregates
        from hr_insight.fairness import run_fairness_audit
        from hr_insight.summary import build_safe_summary

        as_of = datetime.date(2026, 4, 30)
        at, fr, qr, sr = _build_full_pipeline_inputs(as_of=as_of, include_salaries="all", small_div_size=3)
        agg_full = compute_aggregates(
            at, fr, qr, as_of=as_of, horizon_days=180, annual_rate=0.15, score_result=sr, fallback_mode=False
        )
        # Make fairness audit over first 30 active employees
        audit_tables, _, _ = _make_fairness_inputs(as_of=as_of)
        # Re-key to match at's first 30 employee_ids
        first_30 = list(fr.employee_ids[:30])
        for row, new_id in zip(audit_tables["employees"], first_30):
            row["employee_id"] = new_id
        for row in audit_tables["attendance_sick_days"]:
            idx = int(row["employee_id"].split("_")[1]) - 1
            row["employee_id"] = first_30[idx]
        for row in audit_tables["health_leave_requests"]:
            idx = int(row["employee_id"].split("_")[1]) - 1
            row["employee_id"] = first_30[idx]
        band_by_emp = {r["employee_id"]: r["band"] for r in sr.employee_records}
        fairness_rep = run_fairness_audit(audit_tables, fr.employee_ids, band_by_emp, as_of=as_of)

        inspect_report = {
            "file": "synthetic.xlsx",
            "sheets": [
                {"name": "v_employees_current", "columns": ["employee_id", "division_name"], "row_count": 53},
            ],
            "hidden_sheets": [{"name": "HiddenNote", "state": "hidden"}],
            "comment_counts": {"v_employees_current": 2},
            "total_comments": 2,
        }
        gate_full = ModelGateState(
            mode="full",
            model_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
            model_sha256="a" * 64,
            model_version="scorecard-v1",
            horizon_days=180,
            holdout_status="passed",
            survey_variant_active=False,
            not_validated_banner=False,
            active_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
            notices=("Using default model.",),
        )

        summary_full = build_safe_summary(
            inspect_report=inspect_report,
            quality_result=qr,
            aggregates=agg_full,
            fairness_report=fairness_rep,
            gate_state=gate_full,
            as_of=as_of,
            annual_rate=0.15,
            excluded_objector_count=2,
        )

        # CRITICAL 489cf8b: NEVER include replacement_cost in safe_summary.json
        raw_text = json.dumps(summary_full, ensure_ascii=False)
        self.assertNotIn("replacement_cost", raw_text)
        self.assertNotIn("cost_base_krw", raw_text)
        self.assertNotIn("employee_records", raw_text)

        # CRITICAL FR-44: ZERO employee IDs or names anywhere in safe_summary
        for rec in sr.employee_records:
            self.assertNotIn(rec["employee_id"], raw_text)
            self.assertNotIn(rec["name"], raw_text)

        self.assertEqual(summary_full["mode"], "full")
        self.assertEqual(summary_full["excluded_objector_count"], 2)
        self.assertEqual(summary_full["schema_counts"]["hidden_sheet_count"], 1)
        self.assertEqual(summary_full["schema_counts"]["total_comments"], 2)
        self.assertIn("band_counts", summary_full["key_counts"])
        self.assertIn("fairness_audit", summary_full)
        self.assertIsNotNone(summary_full["driver_themes"])

        # Deterministic SHA-256
        summary_full_2 = build_safe_summary(
            inspect_report=inspect_report,
            quality_result=qr,
            aggregates=agg_full,
            fairness_report=fairness_rep,
            gate_state=gate_full,
            as_of=as_of,
            annual_rate=0.15,
            excluded_objector_count=2,
        )
        self.assertEqual(canonical_sha256(summary_full), canonical_sha256(summary_full_2))

        # Fallback mode summary
        agg_fb = compute_aggregates(
            at, fr, qr, as_of=as_of, horizon_days=180, annual_rate=None, score_result=None, fallback_mode=True
        )
        gate_fb = ModelGateState(
            mode="fallback",
            model_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
            model_sha256="a" * 64,
            model_version="scorecard-v1",
            horizon_days=180,
            holdout_status="failed",
            survey_variant_active=False,
            not_validated_banner=False,
            active_spec=None,
            notices=("Holdout failed; running in fallback mode.",),
        )
        summary_fb = build_safe_summary(
            inspect_report=inspect_report,
            quality_result=qr,
            aggregates=agg_fb,
            fairness_report=None,
            gate_state=gate_fb,
            as_of=as_of,
            annual_rate=None,
            excluded_objector_count=0,
        )
        fb_text = json.dumps(summary_fb, ensure_ascii=False)
        self.assertNotIn("replacement_cost", fb_text)
        self.assertEqual(summary_fb["mode"], "fallback")
        self.assertEqual(summary_fb["key_counts"]["scored"], 0)
        self.assertNotIn("band_counts", summary_fb["key_counts"])
        self.assertIsNone(summary_fb["driver_themes"])
        self.assertIsNone(summary_fb["fairness_audit"])
        self.assertIsNotNone(summary_fb["fallback_metrics"])


if __name__ == "__main__":
    unittest.main()
