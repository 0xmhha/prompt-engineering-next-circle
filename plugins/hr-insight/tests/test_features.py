"""TDD tests for HR Insight feature registry, signal computation, privacy, and fold isolation."""

from __future__ import annotations

import copy
import datetime
import sys
import unittest
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


AS_OF = datetime.date(2026, 4, 30)


def _month_back(year: int, month: int, k: int) -> str:
    idx = (year * 12 + (month - 1)) - k
    y, m0 = divmod(idx, 12)
    return f"{y:04d}-{m0 + 1:02d}"


def _make_attendance_rows(
    emp_id: str,
    months: int,
    *,
    as_of: datetime.date = AS_OF,
    absent_by_offset: dict[int, float] | None = None,
    overtime_by_offset: dict[int, float] | None = None,
    default_overtime: float = 10.0,
    sick_days: float = 0.0,
) -> list[dict[str, Any]]:
    """Build monthly attendance rows where offset 0 is as_of month, 1 is prior month, etc."""
    absent_map = absent_by_offset or {}
    ot_map = overtime_by_offset or {}
    rows: list[dict[str, Any]] = []
    for offset in range(months - 1, -1, -1):
        pm = _month_back(as_of.year, as_of.month, offset)
        rows.append(
            {
                "employee_id": emp_id,
                "pay_month": pm,
                "scheduled_days": 21.0,
                "attended_days": 21.0,
                "overtime_hours": ot_map.get(offset, default_overtime),
                "late_count": 0,
                "absent_days": absent_map.get(offset, 0.0),
                "sick_days": sick_days,
                "recognized_hours": 180.0,
            }
        )
    return rows


def _base_employee(
    emp_id: str,
    *,
    org_unit_name: str = "EngTeam",
    division_name: str = "Product",
    job_family: str = "Engineering",
    grade_level: int = 3,
    tenure_years: float = 3.0,
    hire_date: datetime.date | None = None,
    base_annual_krw10k: float = 6000.0,
    annual_leave_granted: float = 16.0,
    annual_leave_used: float = 8.0,
    last_rating: str = "B",
) -> dict[str, Any]:
    if hire_date is None:
        hire_date = AS_OF - datetime.timedelta(days=int(round(tenure_years * 365)))
    return {
        "employee_id": emp_id,
        "as_of": AS_OF,
        "name": f"Person_{emp_id}",
        "division_name": division_name,
        "org_unit_name": org_unit_name,
        "job_family": job_family,
        "grade_level": grade_level,
        "grade_title": f"L{grade_level}",
        "role_title": "Engineer",
        "work_schedule": "standard",
        "employment_type": "정규직",
        "contract_end_date": None,
        "employment_status": "재직",
        "base_annual_krw10k": base_annual_krw10k,
        "hire_date": hire_date,
        "tenure_years": tenure_years,
        "age": 32,
        "annual_leave_granted": annual_leave_granted,
        "annual_leave_used": annual_leave_used,
        "last_rating": last_rating,
    }


class TestFeatures(unittest.TestCase):
    """TDD tests for features.py covering S1-S8c, FR-10..FR-13, FR-41, and zero leakage."""

    def test_signal_registry_order_and_metadata(self) -> None:
        from hr_insight.features import RATING_ORDER, SIGNAL_REGISTRY, SignalSpec

        expected_ids = (
            "S1",
            "S2a",
            "S2b",
            "S3",
            "S4",
            "S5",
            "S6",
            "S7a",
            "S7b",
            "S8a",
            "S8b",
            "S8c",
        )
        self.assertEqual(tuple(s.id for s in SIGNAL_REGISTRY), expected_ids)
        self.assertEqual(RATING_ORDER, {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1})

        by_id = {s.id: s for s in SIGNAL_REGISTRY}
        for spec in SIGNAL_REGISTRY:
            self.assertIsInstance(spec, SignalSpec)
            self.assertEqual(spec.direction, 1)
            self.assertIn(spec.kind, ("actionable", "context"))
            self.assertTrue(spec.required_tables)
            self.assertTrue(spec.required_columns)
            self.assertTrue(spec.description)

        self.assertEqual(by_id["S1"].kind, "context")
        self.assertEqual(by_id["S7a"].kind, "context")
        self.assertEqual(by_id["S7b"].kind, "context")
        for sid in ("S2a", "S2b", "S3", "S4", "S5", "S6", "S8a", "S8b", "S8c"):
            self.assertEqual(by_id[sid].kind, "actionable")

        expected_points = {
            "S1": 2,
            "S2a": 3,
            "S2b": 1,
            "S3": 1,
            "S4": 2,
            "S5": 2,
            "S6": 1,
            "S7a": 2,
            "S7b": 2,
            "S8a": 2,
            "S8b": 2,
            "S8c": 1,
        }
        for sid, pts in expected_points.items():
            self.assertEqual(by_id[sid].research_points, pts)
            self.assertEqual(by_id[sid].survey_gated, sid in {"S8a", "S8b", "S8c"})

    def test_statutory_annual_leave_entitlement(self) -> None:
        from hr_insight.features import statutory_annual_leave_entitlement

        self.assertIsNone(statutory_annual_leave_entitlement(None))
        self.assertEqual(statutory_annual_leave_entitlement(0.0), 0.0)
        self.assertEqual(statutory_annual_leave_entitlement(0.5), 6.0)
        self.assertEqual(statutory_annual_leave_entitlement(0.99), 11.0)
        self.assertEqual(statutory_annual_leave_entitlement(1.0), 15.0)
        self.assertEqual(statutory_annual_leave_entitlement(2.9), 15.0)
        self.assertEqual(statutory_annual_leave_entitlement(3.0), 16.0)
        self.assertEqual(statutory_annual_leave_entitlement(5.0), 17.0)
        self.assertEqual(statutory_annual_leave_entitlement(21.0), 25.0)
        self.assertEqual(statutory_annual_leave_entitlement(30.0), 25.0)

    def test_s1_early_tenure_and_legal_context(self) -> None:
        from hr_insight.features import compute_features

        tables = {
            "employees_current": [
                _base_employee("E1", tenure_years=0.75, annual_leave_used=4.0),
                _base_employee("E2", tenure_years=1.0, annual_leave_used=10.0),
                _base_employee(
                    "E3",
                    tenure_years=None,  # type: ignore[arg-type]
                    hire_date=datetime.date(2025, 10, 1),
                    annual_leave_used=3.0,
                ),
            ],
            "compensation": [
                {
                    "comp_id": "C1",
                    "employee_id": "E1",
                    "effective_from": datetime.date(2025, 8, 1),
                    "effective_to": None,
                    "base_annual_krw10k": 5500.0,
                    "pay_band_code": "B3",
                    "band_min_krw10k": 5000.0,
                    "band_max_krw10k": 7000.0,
                    "change_reason": "신규입사",
                    "change_pct": 0.0,
                    "recorded_at": datetime.date(2025, 8, 1),
                }
            ],
        }
        # Set E1 salary to 5500 so pay_band_position = (5500 - 5000) / (7000 - 5000) = 0.25
        tables["employees_current"][0]["base_annual_krw10k"] = 5500.0

        res = compute_features(tables, AS_OF)
        self.assertEqual(res.employee_ids, ("E1", "E2", "E3"))
        self.assertEqual(res.rows["E1"]["S1"], 1.0)
        self.assertEqual(res.details["E1"]["S1"]["points"], 2.0)
        self.assertTrue(res.details["E1"]["S1"]["fired"])
        self.assertEqual(res.rows["E2"]["S1"], 0.0)
        self.assertEqual(res.details["E2"]["S1"]["points"], 0.0)
        self.assertEqual(res.rows["E3"]["S1"], 1.0)  # ~0.58 years from hire_date

        self.assertEqual(res.legal_context["E1"]["statutory_leave_entitlement"], 9.0)
        self.assertAlmostEqual(res.legal_context["E1"]["leave_use_ratio"], 4.0 / 9.0)
        self.assertAlmostEqual(res.legal_context["E1"]["pay_band_position"], 0.25)

    def test_s2a_s2b_rules_mutual_exclusion_peer_hierarchy_and_fallbacks(self) -> None:
        from hr_insight.features import compute_features

        # Build 5 peers in (Engineering, 3) so peer group median uses (job_family, grade_level)
        # Raises: 2.0, 3.0, 4.0, 6.0, 8.0 -> peer median = 4.0
        employees = [
            # E1: rating A, raise 3.0 <= 4.0, compa = 5400 / 6000 = 0.90 < 1.0 -> S2a fires (not S2b!)
            _base_employee("E1", last_rating="A", base_annual_krw10k=5400.0, tenure_years=3.0),
            # E2: rating B, raise 2.0 <= 4.0, compa = 5400 / 6000 = 0.90 < 0.95 -> S2b fires
            _base_employee("E2", last_rating="B", base_annual_krw10k=5400.0, tenure_years=3.0),
            # E3: rating S, raise 6.0 > 4.0, compa = 5400 / 6000 = 0.90 -> S2a False (AND rule!), S2b False
            _base_employee("E3", last_rating="S", base_annual_krw10k=5400.0, tenure_years=3.0),
            # E4: rating B, raise 8.0 > 4.0, compa = 6200 / 6000 = 1.03 -> neither fires
            _base_employee("E4", last_rating="B", base_annual_krw10k=6200.0, tenure_years=3.0),
            # E5: rating A, raise 4.0 <= 4.0, compa = 6100 / 6000 = 1.016 >= 1.0 -> S2a False, S2b False
            _base_employee("E5", last_rating="A", base_annual_krw10k=6100.0, tenure_years=3.0),
            # E6: different job_family/grade (n=1 -> falls back to org_unit_name EngTeam or org),
            # rating B, tenure 3.0, NO raise in >= 24 months (last raise 2024-04-30 = 24m ago) -> S2b fires
            _base_employee(
                "E6",
                job_family="Design",
                grade_level=4,
                last_rating="B",
                base_annual_krw10k=6500.0,
                tenure_years=3.0,
            ),
            # E7: rating A, missing compa_ratio (band_min/max None), raise 3.0 <= median -> S2a fallback fires!
            _base_employee("E7", last_rating="A", base_annual_krw10k=5800.0, tenure_years=3.0),
            # E8: rating S, missing regular raise history, compa 5500/6000 = 0.917 < 0.95 -> S2a fallback fires!
            _base_employee("E8", last_rating="S", base_annual_krw10k=5500.0, tenure_years=1.5),
            # E9: rating S, missing regular raise history, compa 5800/6000 = 0.967 >= 0.95 -> S2a fallback False!
            _base_employee("E9", last_rating="S", base_annual_krw10k=5800.0, tenure_years=1.5),
        ]
        comp = [
            # E1 also has a later '신규입사' date-inversion row with 0.0 -> must still read '정기인상' = 3.0!
            {
                "comp_id": "C1a",
                "employee_id": "E1",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 5400.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "정기인상",
                "change_pct": 3.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            {
                "comp_id": "C1b",
                "employee_id": "E1",
                "effective_from": datetime.date(2026, 3, 1),
                "effective_to": None,
                "base_annual_krw10k": 5400.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "신규입사",
                "change_pct": 0.0,
                "recorded_at": datetime.date(2026, 3, 1),
            },
            {
                "comp_id": "C2",
                "employee_id": "E2",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 5400.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "regular_raise",
                "change_pct": 2.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            {
                "comp_id": "C3",
                "employee_id": "E3",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 5400.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "정기인상",
                "change_pct": 6.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            {
                "comp_id": "C4",
                "employee_id": "E4",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 6200.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "정기인상",
                "change_pct": 8.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            {
                "comp_id": "C5",
                "employee_id": "E5",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 6100.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "정기인상",
                "change_pct": 4.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            # E6: last raise exactly 24 months ago (2024-04-30), compa = 6500/6000 > 1.0
            {
                "comp_id": "C6",
                "employee_id": "E6",
                "effective_from": datetime.date(2024, 4, 30),
                "effective_to": None,
                "base_annual_krw10k": 6500.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "정기인상",
                "change_pct": 7.0,
                "recorded_at": datetime.date(2024, 4, 30),
            },
            # E7: missing band_min/max -> compa_ratio None, raise = 3.0
            {
                "comp_id": "C7",
                "employee_id": "E7",
                "effective_from": datetime.date(2026, 1, 1),
                "effective_to": None,
                "base_annual_krw10k": 5800.0,
                "pay_band_code": None,
                "band_min_krw10k": None,
                "band_max_krw10k": None,
                "change_reason": "정기인상",
                "change_pct": 3.0,
                "recorded_at": datetime.date(2026, 1, 1),
            },
            # E8: only hire row, no regular raise, compa = 5500/6000 = 0.9167 < 0.95
            {
                "comp_id": "C8",
                "employee_id": "E8",
                "effective_from": datetime.date(2024, 11, 1),
                "effective_to": None,
                "base_annual_krw10k": 5500.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "신규입사",
                "change_pct": 0.0,
                "recorded_at": datetime.date(2024, 11, 1),
            },
            # E9: only hire row, no regular raise, compa = 5800/6000 = 0.9667 >= 0.95
            {
                "comp_id": "C9",
                "employee_id": "E9",
                "effective_from": datetime.date(2024, 11, 1),
                "effective_to": None,
                "base_annual_krw10k": 5800.0,
                "pay_band_code": "B3",
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "신규입사",
                "change_pct": 0.0,
                "recorded_at": datetime.date(2024, 11, 1),
            },
        ]
        res = compute_features({"employees_current": employees, "compensation": comp}, AS_OF)

        self.assertEqual((res.rows["E1"]["S2a"], res.rows["E1"]["S2b"]), (1.0, 0.0))
        self.assertEqual((res.rows["E2"]["S2a"], res.rows["E2"]["S2b"]), (0.0, 1.0))
        self.assertEqual((res.rows["E3"]["S2a"], res.rows["E3"]["S2b"]), (0.0, 0.0))
        self.assertEqual((res.rows["E4"]["S2a"], res.rows["E4"]["S2b"]), (0.0, 0.0))
        self.assertEqual((res.rows["E5"]["S2a"], res.rows["E5"]["S2b"]), (0.0, 0.0))
        self.assertEqual((res.rows["E6"]["S2a"], res.rows["E6"]["S2b"]), (0.0, 1.0))
        self.assertEqual((res.rows["E7"]["S2a"], res.rows["E7"]["S2b"]), (1.0, 0.0))
        self.assertEqual((res.rows["E8"]["S2a"], res.rows["E8"]["S2b"]), (1.0, 0.0))
        self.assertEqual((res.rows["E9"]["S2a"], res.rows["E9"]["S2b"]), (0.0, 0.0))

        # Verify S2 mutual exclusion in signal_coverage max points (max(S2a, S2b) = 3, not 4)
        self.assertEqual(res.signal_coverage["E1"]["applicable_max_points"], 5)  # S1(2) + S2(3)

    def test_s3_rating_drop_finalized_and_ineligibility(self) -> None:
        from hr_insight.features import compute_features

        tables = {
            "employees_current": [
                _base_employee("E1"),
                _base_employee("E2"),
                _base_employee("E3"),
                _base_employee("E4"),
            ],
            "performance_reviews": [
                # E1: annual drop A -> B finalized within 12m -> S3=1.0
                {"review_id": "R1", "cycle_id": "2024-H2", "employee_id": "E1", "status": "확정", "final_rating": "A", "finalized_at": datetime.date(2025, 1, 15)},
                {"review_id": "R2", "cycle_id": "2025-H2", "employee_id": "E1", "status": "확정", "final_rating": "B", "finalized_at": datetime.date(2026, 1, 15)},
                # E2: drop only in unfinalized/post-as_of cycle -> prior finalized A->A -> S3=0.0
                {"review_id": "R3", "cycle_id": "2025-H1", "employee_id": "E2", "status": "finalized", "final_rating": "A", "finalized_at": datetime.date(2025, 7, 15)},
                {"review_id": "R4", "cycle_id": "2025-H2", "employee_id": "E2", "status": "finalized", "final_rating": "A", "finalized_at": datetime.date(2026, 1, 15)},
                {"review_id": "R5", "cycle_id": "2026-H1", "employee_id": "E2", "status": "진행중", "final_rating": "C", "finalized_at": datetime.date(2026, 4, 20)},
                {"review_id": "R6", "cycle_id": "2026-H1", "employee_id": "E2", "status": "확정", "final_rating": "D", "finalized_at": datetime.date(2026, 7, 20)},
                # E3: only 1 finalized review -> NA (None)
                {"review_id": "R7", "cycle_id": "2025-H2", "employee_id": "E3", "status": "확정", "final_rating": "B", "finalized_at": datetime.date(2026, 1, 15)},
                # E4: drop happened > 12m ago (latest finalized 2025-01-15) -> 0.0
                {"review_id": "R8", "cycle_id": "2023-H2", "employee_id": "E4", "status": "확정", "final_rating": "S", "finalized_at": datetime.date(2024, 1, 15)},
                {"review_id": "R9", "cycle_id": "2024-H2", "employee_id": "E4", "status": "확정", "final_rating": "A", "finalized_at": datetime.date(2025, 1, 15)},
            ],
        }
        res = compute_features(tables, AS_OF)
        self.assertEqual(res.rows["E1"]["S3"], 1.0)
        self.assertEqual(res.rows["E2"]["S3"], 0.0)
        self.assertIsNone(res.rows["E3"]["S3"])
        self.assertEqual(res.rows["E4"]["S3"], 0.0)

    def test_s4_promotion_held_back_sa_bonus_and_zero_contrast_guard(self) -> None:
        from hr_insight.features import compute_features

        tables = {
            "employees_current": [
                _base_employee("E1", last_rating="A"),
                _base_employee("E2", last_rating="B"),
                _base_employee("E3", last_rating="S"),
            ],
            "promotion_reviews": [
                # E1: held back + A -> value 1.0 (2 points)
                {"promotion_review_id": "P1", "employee_id": "E1", "result": "보류", "decided_at": datetime.date(2026, 3, 1)},
                # E2: held back + B -> value 0.5 (1 point)
                {"promotion_review_id": "P2", "employee_id": "E2", "result": "held_back", "decided_at": datetime.date(2025, 11, 1)},
                # E3: held back > 12 months ago -> 0.0
                {"promotion_review_id": "P3", "employee_id": "E3", "result": "보류", "decided_at": datetime.date(2025, 3, 1)},
            ],
        }
        res = compute_features(tables, AS_OF)
        self.assertEqual(res.rows["E1"]["S4"], 1.0)
        self.assertEqual(res.details["E1"]["S4"]["points"], 2.0)
        self.assertEqual(res.rows["E2"]["S4"], 0.5)
        self.assertEqual(res.details["E2"]["S4"]["points"], 1.0)
        self.assertEqual(res.rows["E3"]["S4"], 0.0)
        self.assertEqual(res.details["E3"]["S4"]["points"], 0.0)

        # Zero-contrast guard emitted when all promotion_reviews rows <= as_of are held back
        warnings = res.fitted_params.get("warnings", [])
        self.assertTrue(any("contrast" in w.lower() or "promot" in w.lower() for w in warnings))

    def test_s5_adaptive_window_blip_guard_and_ineligible_skip(self) -> None:
        from hr_insight.features import compute_features

        # E1: 12m history, 6m trailing=2.0 > 6m prior=1.0 -> fires (1.0)
        # E2: 12m history, 6m trailing=1.0 > 6m prior=0.0, but trailing < 2 -> does NOT fire (0.0)
        # E3: 8m history, 3m trailing=2.0 > 3m prior=0.0 -> fires (1.0)
        # E4: 4m history (<6m) -> NA (None)
        attendance = (
            _make_attendance_rows("E1", 12, absent_by_offset={1: 1.0, 2: 1.0, 8: 1.0})
            + _make_attendance_rows("E2", 12, absent_by_offset={0: 1.0})
            + _make_attendance_rows("E3", 8, absent_by_offset={0: 2.0})
            + _make_attendance_rows("E4", 4, absent_by_offset={0: 3.0})
        )
        tables = {
            "employees_current": [
                _base_employee("E1", tenure_years=2.0),
                _base_employee("E2", tenure_years=2.0),
                _base_employee("E3", tenure_years=0.7),
                _base_employee("E4", tenure_years=0.35),
            ],
            "attendance_monthly": attendance,
        }
        res = compute_features(tables, AS_OF)
        self.assertEqual(res.rows["E1"]["S5"], 1.0)
        self.assertEqual(res.rows["E2"]["S5"], 0.0)
        self.assertEqual(res.rows["E3"]["S5"], 1.0)
        self.assertIsNone(res.rows["E4"]["S5"])
        self.assertIn("S5", res.signal_coverage["E4"]["skipped_signals"])
        self.assertNotIn("S5", res.signal_coverage["E4"]["applicable_signals"])

    def test_s6_overtime_rise_and_team_median(self) -> None:
        from hr_insight.features import compute_features

        # Team A trailing 3m means: E1=30, E2=20, E3=10 -> team median = 20
        # E1: prior=10 -> trailing=30 (+200% >= +25% AND 30 > 20) -> S6=1.0
        # E2: prior=10 -> trailing=20 (+100% >= +25% BUT 20 == 20 not > 20) -> S6=0.0
        # E3: prior=20 -> trailing=10 -> S6=0.0
        # E4: prior=0 -> trailing=25 (> 0 AND 25 > 20) -> S6=1.0
        # E5: 5m history (< 6m) -> NA (None)
        attendance = (
            _make_attendance_rows("E1", 6, overtime_by_offset={0: 30, 1: 30, 2: 30, 3: 10, 4: 10, 5: 10})
            + _make_attendance_rows("E2", 6, overtime_by_offset={0: 20, 1: 20, 2: 20, 3: 10, 4: 10, 5: 10})
            + _make_attendance_rows("E3", 6, overtime_by_offset={0: 10, 1: 10, 2: 10, 3: 20, 4: 20, 5: 20})
            + _make_attendance_rows("E4", 6, overtime_by_offset={0: 25, 1: 25, 2: 25, 3: 0, 4: 0, 5: 0})
            + _make_attendance_rows("E5", 5, overtime_by_offset={0: 40, 1: 40, 2: 40, 3: 5, 4: 5})
        )
        tables = {
            "employees_current": [
                _base_employee("E1"),
                _base_employee("E2"),
                _base_employee("E3"),
                _base_employee("E4"),
                _base_employee("E5", tenure_years=0.4),
            ],
            "attendance_monthly": attendance,
        }
        res = compute_features(tables, AS_OF)
        self.assertEqual(res.rows["E1"]["S6"], 1.0)
        self.assertEqual(res.rows["E2"]["S6"], 0.0)
        self.assertEqual(res.rows["E3"]["S6"], 0.0)
        self.assertEqual(res.rows["E4"]["S6"], 1.0)
        self.assertIsNone(res.rows["E5"]["S6"])
        self.assertAlmostEqual(res.legal_context["E1"]["overtime_change_pct"], 200.0)

    def test_s7a_s7b_auto_skip_and_active_history(self) -> None:
        from hr_insight.features import compute_features

        # Case 1: active-only snapshot with no pre-as_of exits or lead changes (only post-as_of!)
        tables_empty = {
            "employees_current": [_base_employee("E1", org_unit_name="TeamA")],
            "personnel_actions": [
                {"action_id": "A1", "employee_id": "E1", "effective_date": datetime.date(2024, 1, 1), "action_type": "부서이동", "description": "이동"},
                {"action_id": "A2", "employee_id": "E1", "effective_date": datetime.date(2026, 6, 1), "action_type": "팀장변경", "description": "post as_of"},
            ],
        }
        res_empty = compute_features(tables_empty, AS_OF)
        self.assertIn("S7a", res_empty.dataset_skipped_signals)
        self.assertIn("S7b", res_empty.dataset_skipped_signals)
        self.assertIsNone(res_empty.rows["E1"]["S7a"])
        self.assertIsNone(res_empty.rows["E1"]["S7b"])

        # Case 2: real pre-as_of voluntary exit (TeamA) & lead change (TeamB)
        tables_active = {
            "employees_current": [
                _base_employee("E1", org_unit_name="TeamA"),
                _base_employee("E2", org_unit_name="TeamB"),
            ],
            "personnel_actions": [
                # Former member of TeamA exited voluntarily 2 months before as_of
                {
                    "action_id": "A1",
                    "employee_id": "E_OLD",
                    "org_unit_name": "TeamA",
                    "effective_date": datetime.date(2026, 2, 15),
                    "action_type": "voluntary_exit",
                    "description": "TeamA 자발적퇴사",
                },
                # Involuntary exit in TeamB must NOT count as voluntary exit for S7a
                {
                    "action_id": "A2",
                    "employee_id": "E_INV",
                    "org_unit_name": "TeamB",
                    "effective_date": datetime.date(2026, 3, 1),
                    "action_type": "권고사직",
                    "description": "TeamB 권고사직",
                },
                # TeamB lead changed 4 months before as_of
                {
                    "action_id": "A3",
                    "employee_id": "E2",
                    "effective_date": datetime.date(2025, 12, 20),
                    "action_type": "팀장변경",
                    "description": "TeamB 팀장변경",
                },
            ],
        }
        res_active = compute_features(tables_active, AS_OF)
        self.assertNotIn("S7a", res_active.dataset_skipped_signals)
        self.assertNotIn("S7b", res_active.dataset_skipped_signals)
        self.assertEqual(res_active.rows["E1"]["S7a"], 1.0)
        self.assertEqual(res_active.rows["E2"]["S7a"], 0.0)
        self.assertEqual(res_active.rows["E1"]["S7b"], 0.0)
        self.assertEqual(res_active.rows["E2"]["S7b"], 1.0)

    def test_s8_d3_gate_multiscale_standardization_health_exclusion_and_cross_wave(self) -> None:
        from hr_insight.features import compute_features

        # Construct 6 employees across 2 closed waves (W1, W2 <= as_of) and 1 post-as_of wave (W3)
        employees = [_base_employee(f"E{i}") for i in range(1, 7)]
        surveys = [
            {"survey_id": "W1", "closed_at": datetime.date(2025, 10, 31)},
            {"survey_id": "W2", "closed_at": datetime.date(2026, 3, 31)},
            {"survey_id": "W3", "closed_at": datetime.date(2026, 6, 30)},  # post-as_of!
        ]
        questions = [
            # Wave 1
            {"survey_id": "W1", "question_id": "Q01", "seq": 1, "dimension": "engagement", "scale": "likert5"},
            {"survey_id": "W1", "question_id": "Q09", "seq": 2, "dimension": "recommend", "scale": "nps0_10"},
            {"survey_id": "W1", "question_id": "Q10", "seq": 3, "dimension": "manager", "scale": "likert5"},
            {"survey_id": "W1", "question_id": "Q11", "seq": 4, "dimension": "burnout", "scale": "likert5"},
            # Wave 2
            {"survey_id": "W2", "question_id": "Q01", "seq": 1, "dimension": "engagement", "scale": "likert5"},
            {"survey_id": "W2", "question_id": "Q09", "seq": 2, "dimension": "recommend", "scale": "nps0_10"},
            {"survey_id": "W2", "question_id": "Q10", "seq": 3, "dimension": "manager", "scale": "likert5"},
            {"survey_id": "W2", "question_id": "Q11", "seq": 4, "dimension": "stress", "scale": "likert5"},
            # Wave 3 (post-as_of)
            {"survey_id": "W3", "question_id": "Q01", "seq": 1, "dimension": "engagement", "scale": "likert5"},
        ]

        # E1..E5 respond to W1 & W2; E6 does NOT respond to W2 (non-response -> None, never penalized!)
        # W1 values: E1..E5 high on E1 (5, 9, 4) -> wait: make E1 drop sharply in W2!
        # W1 Q01: [5, 4, 4, 4, 3]
        # W1 Q09: [10, 8, 8, 8, 6]
        # W1 Q10: [5, 4, 4, 4, 3]
        # W2 Q01: [1, 4, 4, 4, 4]  -> E1 z is strongly <= -1.0
        # W2 Q09: [0, 8, 8, 8, 8]  -> E1 z is strongly <= -1.0 (nps0_10 standardized per item!)
        # W2 Q10: [4, 4, 4, 4, 1]  -> E5 manager z is strongly <= -1.0; E1 manager is normal!
        w1_vals = {
            "E1": {"Q01": 5.0, "Q09": 10.0, "Q10": 5.0, "Q11": 1.0},
            "E2": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 3.0},
            "E3": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 3.0},
            "E4": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 3.0},
            "E5": {"Q01": 3.0, "Q09": 6.0, "Q10": 3.0, "Q11": 5.0},
        }
        w2_vals = {
            "E1": {"Q01": 1.0, "Q09": 0.0, "Q10": 4.0, "Q11": 5.0},
            "E2": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 1.0},
            "E3": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 1.0},
            "E4": {"Q01": 4.0, "Q09": 8.0, "Q10": 4.0, "Q11": 1.0},
            "E5": {"Q01": 4.0, "Q09": 8.0, "Q10": 1.0, "Q11": 1.0},
        }
        responses = []
        answers = []
        for wave, vals_by_emp in (("W1", w1_vals), ("W2", w2_vals)):
            for eid, qmap in vals_by_emp.items():
                rid = f"{wave}_{eid}"
                responses.append({"response_id": rid, "survey_id": wave, "employee_id": eid, "status": "completed"})
                for qid, val in qmap.items():
                    answers.append({"answer_id": f"{rid}_{qid}", "response_id": rid, "question_id": qid, "employee_id": eid, "value": val})
        # Add post-as_of W3 response that would flip E2 if leaked
        responses.append({"response_id": "W3_E2", "survey_id": "W3", "employee_id": "E2", "status": "completed"})
        answers.append({"answer_id": "W3_E2_Q01", "response_id": "W3_E2", "question_id": "Q01", "employee_id": "E2", "value": 1.0})

        tables = {
            "employees_current": employees,
            "surveys": surveys,
            "survey_questions": questions,
            "survey_responses": responses,
            "survey_answers": answers,
        }

        # 1. Default survey_identified=False -> D3 gated OFF
        res_gated = compute_features(tables, AS_OF, survey_identified=False)
        for sid in ("S8a", "S8b", "S8c"):
            self.assertIn(sid, res_gated.dataset_skipped_signals)
            for eid in res_gated.employee_ids:
                self.assertIsNone(res_gated.rows[eid][sid])

        # 2. survey_identified=True -> S8a, S8b, S8c active
        res_open = compute_features(tables, AS_OF, survey_identified=True)
        for sid in ("S8a", "S8b", "S8c"):
            self.assertNotIn(sid, res_open.dataset_skipped_signals)

        # E1: low S8a (1.0), normal S8b (0.0), sharp drop S8c (1.0)
        self.assertEqual(res_open.rows["E1"]["S8a"], 1.0)
        self.assertEqual(res_open.rows["E1"]["S8b"], 0.0)
        self.assertEqual(res_open.rows["E1"]["S8c"], 1.0)

        # E2: normal across all, W3 ignored
        self.assertEqual(res_open.rows["E2"]["S8a"], 0.0)
        self.assertEqual(res_open.rows["E2"]["S8b"], 0.0)
        self.assertEqual(res_open.rows["E2"]["S8c"], 0.0)

        # E5: low manager score S8b (1.0), normal S8a (0.0)
        self.assertEqual(res_open.rows["E5"]["S8a"], 0.0)
        self.assertEqual(res_open.rows["E5"]["S8b"], 1.0)

        # E6: non-respondent -> None (never penalized!)
        self.assertIsNone(res_open.rows["E6"]["S8a"])
        self.assertIsNone(res_open.rows["E6"]["S8b"])
        self.assertIsNone(res_open.rows["E6"]["S8c"])

        # 3. Verify burnout/stress health items are completely ignored
        tables_health_perturbed = copy.deepcopy(tables)
        for ans in tables_health_perturbed["survey_answers"]:
            if ans["question_id"] == "Q11":
                ans["value"] = 5.0 if ans["employee_id"] == "E2" else 1.0
        res_health = compute_features(tables_health_perturbed, AS_OF, survey_identified=True)
        self.assertEqual(res_health.rows, res_open.rows)

    def test_cv_fold_zero_leakage_via_fitted_params(self) -> None:
        from hr_insight.features import compute_features

        train_tables = {
            "employees_current": [
                _base_employee(f"T{i}", last_rating="A", base_annual_krw10k=5400.0)
                for i in range(1, 6)
            ],
            "compensation": [
                {
                    "comp_id": f"CT{i}",
                    "employee_id": f"T{i}",
                    "effective_from": datetime.date(2026, 1, 1),
                    "effective_to": None,
                    "base_annual_krw10k": 5400.0,
                    "pay_band_code": "B3",
                    "band_min_krw10k": 5000.0,
                    "band_max_krw10k": 7000.0,
                    "change_reason": "정기인상",
                    "change_pct": 5.0,  # train median = 5.0
                    "recorded_at": datetime.date(2026, 1, 1),
                }
                for i in range(1, 6)
            ],
        }
        train_res = compute_features(train_tables, AS_OF)

        # Val employee V1 has raise 4.5 <= train_median(5.0), while val peers V2..V5 have 1.0!
        # Without fitted_params, val median would be 1.0 (4.5 > 1.0 -> S2a=0).
        # With fitted_params from train, val must compare against 5.0 (4.5 <= 5.0 -> S2a=1)!
        val_tables = {
            "employees_current": [
                _base_employee("V1", last_rating="A", base_annual_krw10k=5400.0),
                *[_base_employee(f"V{i}", last_rating="B", base_annual_krw10k=5400.0) for i in range(2, 7)],
            ],
            "compensation": [
                {
                    "comp_id": "CV1",
                    "employee_id": "V1",
                    "effective_from": datetime.date(2026, 1, 1),
                    "effective_to": None,
                    "base_annual_krw10k": 5400.0,
                    "pay_band_code": "B3",
                    "band_min_krw10k": 5000.0,
                    "band_max_krw10k": 7000.0,
                    "change_reason": "정기인상",
                    "change_pct": 4.5,
                    "recorded_at": datetime.date(2026, 1, 1),
                },
                *[
                    {
                        "comp_id": f"CV{i}",
                        "employee_id": f"V{i}",
                        "effective_from": datetime.date(2026, 1, 1),
                        "effective_to": None,
                        "base_annual_krw10k": 5400.0,
                        "pay_band_code": "B3",
                        "band_min_krw10k": 5000.0,
                        "band_max_krw10k": 7000.0,
                        "change_reason": "정기인상",
                        "change_pct": 1.0,
                        "recorded_at": datetime.date(2026, 1, 1),
                    }
                    for i in range(2, 7)
                ],
            ],
        }
        val_res = compute_features(val_tables, AS_OF, fitted_params=train_res.fitted_params)
        self.assertEqual(val_res.rows["V1"]["S2a"], 1.0)

    def test_protected_attribute_invariance_fr13_fr41(self) -> None:
        from hr_insight.features import compute_features

        base_tables = {
            "employees_current": [
                _base_employee("E1", tenure_years=0.8, last_rating="A", base_annual_krw10k=5400.0),
                _base_employee("E2", tenure_years=3.2, last_rating="B", base_annual_krw10k=6100.0),
            ],
            "employees_master": [
                {
                    "employee_id": "E1",
                    "name": "Person_E1",
                    "sex": "F",
                    "birth_date": datetime.date(1995, 3, 10),
                    "hire_date": datetime.date(2025, 7, 1),
                    "nationality": "KR",
                    "marital_status": "single",
                    "residence_district": "Seoul Gangnam",
                },
                {
                    "employee_id": "E2",
                    "name": "Person_E2",
                    "sex": "M",
                    "birth_date": datetime.date(1985, 11, 20),
                    "hire_date": datetime.date(2023, 2, 1),
                    "nationality": "KR",
                    "marital_status": "married",
                    "residence_district": "Gyeonggi Bundang",
                },
            ],
            "compensation": [
                {
                    "comp_id": "C1",
                    "employee_id": "E1",
                    "effective_from": datetime.date(2026, 1, 1),
                    "effective_to": None,
                    "base_annual_krw10k": 5400.0,
                    "pay_band_code": "B3",
                    "band_min_krw10k": 5000.0,
                    "band_max_krw10k": 7000.0,
                    "change_reason": "정기인상",
                    "change_pct": 2.0,
                    "recorded_at": datetime.date(2026, 1, 1),
                },
                {
                    "comp_id": "C2",
                    "employee_id": "E2",
                    "effective_from": datetime.date(2026, 1, 1),
                    "effective_to": None,
                    "base_annual_krw10k": 6100.0,
                    "pay_band_code": "B3",
                    "band_min_krw10k": 5000.0,
                    "band_max_krw10k": 7000.0,
                    "change_reason": "정기인상",
                    "change_pct": 5.0,
                    "recorded_at": datetime.date(2026, 1, 1),
                },
            ],
            "attendance_monthly": (
                _make_attendance_rows("E1", 8, absent_by_offset={0: 2.0}, overtime_by_offset={0: 25, 1: 25, 2: 25, 3: 5, 4: 5, 5: 5}, sick_days=1.0)
                + _make_attendance_rows("E2", 12, absent_by_offset={0: 0.0}, default_overtime=10.0, sick_days=0.0)
            ),
            "leave_requests": [
                {"request_id": "L1", "employee_id": "E1", "leave_type": "병가", "start_date": datetime.date(2026, 2, 1), "requested_days": 3.0, "status": "승인", "requested_at": datetime.date(2026, 2, 1)},
            ],
        }

        perturbed = copy.deepcopy(base_tables)
        perturbed["employees_current"][0]["age"] = 58
        perturbed["employees_current"][1]["age"] = 22
        perturbed["employees_master"][0].update({
            "sex": "M",
            "birth_date": datetime.date(1968, 1, 1),
            "nationality": "US",
            "marital_status": "married",
            "residence_district": "Busan",
        })
        perturbed["employees_master"][1].update({
            "sex": "F",
            "birth_date": datetime.date(2002, 5, 5),
            "nationality": "JP",
            "marital_status": "single",
            "residence_district": "Jeju",
        })
        for row in perturbed["attendance_monthly"]:
            row["sick_days"] = 18.0
        perturbed["leave_requests"].extend([
            {"request_id": "L2", "employee_id": "E2", "leave_type": "육아휴직", "start_date": datetime.date(2026, 3, 1), "requested_days": 10.0, "status": "승인", "requested_at": datetime.date(2026, 2, 15)},
            {"request_id": "L3", "employee_id": "E1", "leave_type": "출산휴가", "start_date": datetime.date(2026, 4, 1), "requested_days": 5.0, "status": "승인", "requested_at": datetime.date(2026, 3, 25)},
        ])

        res_base = compute_features(base_tables, AS_OF)
        res_pert = compute_features(perturbed, AS_OF)

        self.assertEqual(res_base.rows, res_pert.rows)
        self.assertEqual(res_base.details, res_pert.details)
        self.assertEqual(res_base.signal_coverage, res_pert.signal_coverage)
        self.assertEqual(res_base.dataset_skipped_signals, res_pert.dataset_skipped_signals)
        self.assertEqual(res_base.legal_context, res_pert.legal_context)
        self.assertEqual(res_base.fitted_params, res_pert.fitted_params)

    def test_edge_cases_team_median_fallback_prehire_quirk_contrast_ok_and_empty(self) -> None:
        from hr_insight.features import compute_features

        # Empty employees_current handled cleanly
        empty_res = compute_features({"employees_current": []}, AS_OF)
        self.assertEqual(empty_res.employee_ids, ())
        self.assertEqual(empty_res.rows, {})

        # Peer median level-2 fallback (job_family x grade n < 5, org_unit_name n >= 5)
        # TeamA has 5 employees with distinct job_family/grade, raises [1, 2, 5, 8, 9] -> TeamA median = 5.0
        # TeamB has 1 employee with raise 4.0 -> falls back to org median
        employees = [
            _base_employee("A1", org_unit_name="TeamA", job_family="JF1", grade_level=1, last_rating="A", base_annual_krw10k=5400.0, tenure_years=1.5),
            _base_employee("A2", org_unit_name="TeamA", job_family="JF2", grade_level=2, last_rating="B", base_annual_krw10k=6000.0, tenure_years=3.0),
            _base_employee("A3", org_unit_name="TeamA", job_family="JF3", grade_level=3, last_rating="B", base_annual_krw10k=6000.0, tenure_years=3.0),
            _base_employee("A4", org_unit_name="TeamA", job_family="JF4", grade_level=4, last_rating="B", base_annual_krw10k=6000.0, tenure_years=3.0),
            _base_employee("A5", org_unit_name="TeamA", job_family="JF5", grade_level=5, last_rating="B", base_annual_krw10k=6000.0, tenure_years=3.0),
        ]
        comp = [
            {"comp_id": "CA1", "employee_id": "A1", "effective_from": datetime.date(2026, 1, 1), "base_annual_krw10k": 5400.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "정기인상", "change_pct": 5.0, "recorded_at": datetime.date(2026, 1, 1)},
            # Pre-hire pay row quirk for A1 (tenure 1.5 < 2.0 -> MUST NOT trigger S2b 24m freeze!)
            {"comp_id": "CA1_pre", "employee_id": "A1", "effective_from": datetime.date(2023, 1, 1), "base_annual_krw10k": 5000.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "신규입사", "change_pct": 0.0, "recorded_at": datetime.date(2023, 1, 1)},
            {"comp_id": "CA2", "employee_id": "A2", "effective_from": datetime.date(2026, 1, 1), "base_annual_krw10k": 6000.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "정기인상", "change_pct": 1.0, "recorded_at": datetime.date(2026, 1, 1)},
            {"comp_id": "CA3", "employee_id": "A3", "effective_from": datetime.date(2026, 1, 1), "base_annual_krw10k": 6000.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "정기인상", "change_pct": 2.0, "recorded_at": datetime.date(2026, 1, 1)},
            {"comp_id": "CA4", "employee_id": "A4", "effective_from": datetime.date(2026, 1, 1), "base_annual_krw10k": 6000.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "정기인상", "change_pct": 8.0, "recorded_at": datetime.date(2026, 1, 1)},
            {"comp_id": "CA5", "employee_id": "A5", "effective_from": datetime.date(2026, 1, 1), "base_annual_krw10k": 6000.0, "band_min_krw10k": 5000.0, "band_max_krw10k": 7000.0, "change_reason": "정기인상", "change_pct": 9.0, "recorded_at": datetime.date(2026, 1, 1)},
        ]
        promo = [
            {"promotion_review_id": "PR1", "employee_id": "A1", "result": "승진", "decided_at": datetime.date(2026, 3, 1)},
            {"promotion_review_id": "PR2", "employee_id": "A2", "result": "보류", "decided_at": datetime.date(2026, 3, 1)},
        ]
        res = compute_features(
            {"employees_current": employees, "compensation": comp, "promotion_reviews": promo},
            AS_OF,
        )
        self.assertIn("TeamA", res.fitted_params["peer_medians"]["by_org_unit"])
        self.assertEqual(res.fitted_params["peer_medians"]["by_org_unit"]["TeamA"], 5.0)
        self.assertEqual(res.rows["A1"]["S2a"], 1.0)
        self.assertEqual(res.rows["A1"]["S2b"], 0.0)
        # Promoted row present -> no contrast warning
        self.assertEqual(res.warnings, ())
        # A2 has tenure 3.0 and only a 2026 raise, no S4 bonus since rating B
        self.assertEqual(res.rows["A2"]["S4"], 0.5)
        self.assertEqual(res.rows["A1"]["S4"], 0.0)

    def test_s2b_24m_freeze_ignores_pre_hire_rows_with_non_hire_reason(self) -> None:
        from hr_insight.features import compute_features

        # Employee with tenure >= 2.0 (hire_date 2024-05-10), no raise since hire,
        # and a pre-hire quirk row dated 2024-05-05 (< hire_date, > 2024-04-30) with
        # non-hire reason and change_pct > 0 -> must still trigger S2b 24m freeze (1.0).
        employees = [
            _base_employee(
                "E_QUIRK",
                last_rating="B",
                tenure_years=2.0,
                hire_date=datetime.date(2024, 5, 10),
                base_annual_krw10k=6500.0,
            ),
        ]
        comp = [
            {
                "comp_id": "CQ_PRE",
                "employee_id": "E_QUIRK",
                "effective_from": datetime.date(2024, 5, 5),
                "base_annual_krw10k": 6500.0,
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "조정",
                "change_pct": 4.5,
                "recorded_at": datetime.date(2024, 5, 5),
            },
            {
                "comp_id": "CQ_HIRE",
                "employee_id": "E_QUIRK",
                "effective_from": datetime.date(2024, 5, 10),
                "base_annual_krw10k": 6500.0,
                "band_min_krw10k": 5000.0,
                "band_max_krw10k": 7000.0,
                "change_reason": "신규입사",
                "change_pct": 0.0,
                "recorded_at": datetime.date(2024, 5, 10),
            },
        ]
        res = compute_features({"employees_current": employees, "compensation": comp}, AS_OF)
        self.assertEqual(res.rows["E_QUIRK"]["S2b"], 1.0)
        self.assertTrue(res.details["E_QUIRK"]["S2b"]["fired"])
        self.assertTrue(res.details["E_QUIRK"]["S2b"]["actual_value"]["no_raise_24m"])


if __name__ == "__main__":
    unittest.main()
