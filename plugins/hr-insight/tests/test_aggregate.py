"""TDD tests for aggregate.py: Poisson-binomial CIs, Spiegelhalter limits, suppression, D32 cost, and fallback."""

from __future__ import annotations

import datetime
import math
import statistics
import sys
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.cut import apply_as_of_cut  # noqa: E402
from hr_insight.features import FeatureResult, SIGNAL_REGISTRY, compute_features  # noqa: E402
from hr_insight.load import LoadedWorkbook  # noqa: E402
from hr_insight.model import BandAssignment, ProductionScoreResult, assign_risk_bands  # noqa: E402
from hr_insight.quality import QualityResult, run_quality_audit  # noqa: E402


def _brute_force_poisson_binomial_pmf(probs: list[float]) -> list[float]:
    n = len(probs)
    pmf = [0.0] * (n + 1)
    for mask in range(1 << n):
        p_event = 1.0
        k = 0
        for idx, p in enumerate(probs):
            if mask & (1 << idx):
                p_event *= p
                k += 1
            else:
                p_event *= 1.0 - p
        pmf[k] += p_event
    return pmf


def _build_full_pipeline_inputs(
    *,
    as_of: datetime.date = datetime.date(2026, 4, 30),
    include_salaries: str = "all",  # "all" | "partial" | "none"
    contract_end_count: int = 2,
    small_div_size: int = 3,
) -> tuple[dict[str, list[dict[str, object]]], FeatureResult, QualityResult, ProductionScoreResult]:
    """Construct realistic synthetic dataset exercising small cells, hierarchy, salaries, and surveys."""
    employees: list[dict[str, object]] = []
    att_rows: list[dict[str, object]] = []
    comp_rows: list[dict[str, object]] = []
    surveys = [{"survey_id": "SV1", "closed_at": datetime.date(2026, 3, 20)}]
    survey_questions = [
        {"survey_id": "SV1", "question_id": "Q1", "seq": 1, "dimension": "engagement", "scale": "likert5"},
        {"survey_id": "SV1", "question_id": "Q2", "seq": 2, "dimension": "recommend", "scale": "nps0_10"},
    ]
    survey_responses: list[dict[str, object]] = []
    survey_answers: list[dict[str, object]] = []

    # Divisions & teams:
    # - DivSmall: SmallTeam (small_div_size=3 -> <5)
    # - DivMed: MedTeam1 (10), MedTeam2 (10) -> total 20 (complementary hidden if DivSmall is hidden!)
    # - DivBig: BigTeam1 (15), BigTeam2 (15) -> total 30
    layout = [
        ("DivSmall", "SmallTeam", small_div_size),
        ("DivMed", "MedTeam1", 10),
        ("DivMed", "MedTeam2", 10),
        ("DivBig", "BigTeam1", 15),
        ("DivBig", "BigTeam2", 15),
    ]
    idx = 0
    for div, team, count in layout:
        for j in range(count):
            idx += 1
            eid = f"E{idx:03d}"
            is_fixed = idx <= contract_end_count
            end_date = as_of + datetime.timedelta(days=30) if is_fixed else None
            sal: float | None
            if include_salaries == "none":
                sal = None
            elif include_salaries == "partial":
                sal = None if (idx % 3 == 0) else 6000.0 + (idx % 5) * 300.0
            else:
                sal = 6000.0 + (idx % 5) * 300.0

            employees.append(
                {
                    "employee_id": eid,
                    "as_of": as_of,
                    "division_name": div,
                    "org_unit_name": team,
                    "job_family": "Eng" if idx % 2 == 0 else ("Ops" if idx % 5 == 0 else "Sales"),
                    "grade_level": "G1" if j == 0 and div == "DivBig" else ("G2" if idx % 2 == 0 else "G3"),
                    "employment_type": "계약직" if is_fixed else "정규직",
                    "contract_end_date": end_date,
                    "employment_status": "재직",
                    "base_annual_krw10k": sal,
                    "hire_date": as_of - datetime.timedelta(days=int((0.4 + (idx % 9)) * 365)),
                    "tenure_years": 0.4 if idx % 6 == 0 else (1.5 + (idx % 8)),
                    "annual_leave_granted": 15.0,
                    "annual_leave_used": float(4 + (idx % 6)),
                    "last_rating": "A" if idx % 4 == 0 else "B",
                }
            )
            for m_off in range(6):
                month_num = 11 + m_off
                y = 2025 if month_num <= 12 else 2026
                m = month_num if month_num <= 12 else month_num - 12
                att_rows.append(
                    {
                        "employee_id": eid,
                        "pay_month": f"{y:04d}-{m:02d}",
                        "overtime_hours": 20.0 if m_off >= 3 else 10.0,
                        "absent_days": 0.0,
                    }
                )
            if sal is not None:
                comp_rows.append(
                    {
                        "comp_id": f"C{idx}",
                        "employee_id": eid,
                        "effective_from": datetime.date(2026, 1, 1),
                        "recorded_at": datetime.date(2026, 1, 1),
                        "base_annual_krw10k": sal,
                        "band_min_krw10k": 5000.0,
                        "band_max_krw10k": 8000.0,
                        "change_reason": "정기인상",
                        "change_pct": 2.0,
                    }
                )
            rid = f"R{idx}"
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
                    "answer_id": f"QA1_{idx}",
                    "response_id": rid,
                    "question_id": "Q1",
                    "employee_id": eid,
                    "value": float(1 + (idx % 5)),
                }
            )
            survey_answers.append(
                {
                    "answer_id": f"QA2_{idx}",
                    "response_id": rid,
                    "question_id": "Q2",
                    "employee_id": eid,
                    "value": float((idx * 2) % 11),
                }
            )

    loaded = LoadedWorkbook(
        tables={
            "employees_current": employees,
            "attendance_monthly": att_rows,
            "compensation": comp_rows,
            "surveys": surveys,
            "survey_questions": survey_questions,
            "survey_responses": survey_responses,
            "survey_answers": survey_answers,
        },
        audit_tables={"employees": [], "attendance_sick_days": [], "health_leave_requests": []},
        identifiers_by_id={e["employee_id"]: f"Name {e['employee_id']}" for e in employees},
        dropped_hard_drop_columns=(),
        excluded_objector_count=0,
        labels=None,
        date1904=False,
        survey_identified=False,
    )
    cut_res = apply_as_of_cut(loaded, as_of)
    qual_res = run_quality_audit(cut_res)
    feat_res = compute_features(qual_res.active_tables, as_of, survey_identified=False)

    # Build deterministic ProductionScoreResult
    scores = [float(len(feat_res.employee_ids) - i) for i in range(len(feat_res.employee_ids))]
    band_asg = assign_risk_bands(scores)
    records = []
    for i, emp in enumerate(qual_res.active_tables["employees_current"]):
        eid = emp["employee_id"]
        prob = 0.05 + 0.25 * (scores[i] / max(scores))
        drivers = [
            {
                "signal_id": "S1" if i % 2 == 0 else "S2b",
                "kind": "context" if i % 2 == 0 else "actionable",
                "contribution": 1.0,
                "actual_value": 1,
                "event_date": as_of.isoformat(),
                "action_id": "S1" if i % 2 == 0 else "S2b",
            }
        ]
        records.append(
            {
                "employee_id": eid,
                "name": f"Name {eid}",
                "division_name": emp["division_name"],
                "org_unit_name": emp["org_unit_name"],
                "band": band_asg.bands[i],
                "prob": prob,
                "prob_bucket": "10-15%",
                "score": scores[i],
                "drivers": drivers,
                "signal_coverage": feat_res.signal_coverage[eid],
            }
        )

    score_res = ProductionScoreResult(
        employee_records=records,
        band_assignment=band_asg,
        horizon_days=180,
        annual_rate=0.15,
        horizon_target_rate=0.0769,
        calibration_slope=0.46,
        calibration_intercept=-1.5,
        m0_diagnostics=None,
        model_version="scorecard-v1",
        model_family="M0",
        survey_variant_active=False,
        not_validated_banner=False,
    )
    return qual_res.active_tables, feat_res, qual_res, score_res


class TestAggregate(unittest.TestCase):
    """TDD tests for Poisson-binomial CI, Spiegelhalter limits, suppression, D32, and fallback."""

    def test_poisson_binomial_ci_exact_dp(self) -> None:
        from hr_insight.aggregate import poisson_binomial_ci

        self.assertEqual(poisson_binomial_ci([]), (0.0, 0.0, 0.0))
        self.assertEqual(poisson_binomial_ci([0.0, 1.0, 1.0]), (2.0, 2.0, 2.0))
        self.assertEqual(poisson_binomial_ci([0.5]), (0.5, 0.0, 1.0))

        probs = [0.1, 0.4, 0.8]
        pmf = _brute_force_poisson_binomial_pmf(probs)
        # Check CDF quantiles at alpha = 0.25 -> q_low = 0.125, q_high = 0.875
        cdf = []
        acc = 0.0
        for val in pmf:
            acc += val
            cdf.append(acc)
        exp_cnt, lo, hi = poisson_binomial_ci(probs, alpha=0.25)
        self.assertAlmostEqual(exp_cnt, sum(probs), places=12)
        expected_lo = next(k for k, c in enumerate(cdf) if c + 1e-12 >= 0.125)
        expected_hi = next(k for k, c in enumerate(cdf) if c + 1e-12 >= 0.875)
        self.assertEqual(lo, float(expected_lo))
        self.assertEqual(hi, float(expected_hi))

        # Research doc reference check: 7 people at p=0.118
        exp7, lo7, hi7 = poisson_binomial_ci([0.118] * 7, alpha=0.05)
        self.assertAlmostEqual(exp7, 0.826, places=6)
        self.assertEqual(lo7, 0.0)
        self.assertEqual(hi7, 3.0)

        with self.assertRaises(ValueError):
            poisson_binomial_ci([-0.1])
        with self.assertRaises(ValueError):
            poisson_binomial_ci([1.1])

    def test_spiegelhalter_funnel_limits_exact_and_clamped(self) -> None:
        from hr_insight.aggregate import spiegelhalter_funnel_limits

        org_rate = 0.10
        limits = spiegelhalter_funnel_limits(org_rate, [5, 20, 100])
        self.assertEqual(len(limits), 3)

        z95 = statistics.NormalDist().inv_cdf(0.975)
        z998 = statistics.NormalDist().inv_cdf(0.999)
        for row, n in zip(limits, [5, 20, 100]):
            se = math.sqrt(org_rate * (1.0 - org_rate) / n)
            self.assertEqual(row["n"], n)
            self.assertAlmostEqual(row["low_95"], max(0.0, org_rate - z95 * se), places=10)
            self.assertAlmostEqual(row["high_95"], min(1.0, org_rate + z95 * se), places=10)
            self.assertAlmostEqual(row["low_998"], max(0.0, org_rate - z998 * se), places=10)
            self.assertAlmostEqual(row["high_998"], min(1.0, org_rate + z998 * se), places=10)

        self.assertEqual(limits[0]["low_95"], 0.0)
        self.assertEqual(limits[0]["low_998"], 0.0)
        # Monotonic narrowing with increasing n
        self.assertGreater(limits[0]["high_95"], limits[2]["high_95"])
        self.assertGreater(limits[0]["high_998"], limits[2]["high_998"])

    def test_slices_suppression_hierarchy_no_2d_team_slices(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        active_tables, feat_res, qual_res, score_res = _build_full_pipeline_inputs(
            include_salaries="all",
            contract_end_count=2,
            small_div_size=3,
        )
        agg = compute_aggregates(
            active_tables,
            feat_res,
            qual_res,
            as_of=datetime.date(2026, 4, 30),
            horizon_days=180,
            annual_rate=0.15,
            score_result=score_res,
            fallback_mode=False,
            suppress_aggregates=True,
        )

        # FR-34: NEVER 2D slices inside teams (org_unit)
        self.assertEqual(
            set(agg["slices_2d_division"].keys()),
            {"division_x_job_family", "division_x_grade", "division_x_tenure_band"},
        )
        for k in agg["slices_2d_division"]:
            self.assertNotIn("org_unit", k)

        # FR-9: Contract ends counted separately, suppressed when 0 < c < 5
        ce = agg["contract_ends_within_horizon"]
        self.assertTrue(ce["suppressed"])
        self.assertIsNone(ce["count"])

        # FR-35: Hierarchy suppression (DivSmall=3 -> DivSmall and complement DivMed suppressed!)
        div_map = {item["key"]: item for item in agg["slices_1d"]["division"]}
        self.assertTrue(div_map["DivSmall"]["suppressed"])
        self.assertIsNone(div_map["DivSmall"]["count"])
        self.assertTrue(div_map["DivMed"]["suppressed"])
        self.assertIsNone(div_map["DivMed"]["count"])
        self.assertFalse(div_map["DivBig"]["suppressed"])
        self.assertEqual(div_map["DivBig"]["count"], 30)

        # No shown count < 5 and no shown band count < 5 or n - c < 5 anywhere in 1D/2D slices
        for dim_name, items in agg["slices_1d"].items():
            for item in items:
                if item["suppressed"]:
                    self.assertIsNone(item["count"], msg=f"{dim_name}:{item['key']} leaked count")
                    if "band_counts" in item:
                        for b_val in item["band_counts"].values():
                            self.assertIsNone(b_val)
                else:
                    n = item["count"]
                    self.assertGreaterEqual(n, 5)
                    for b_val in item["band_counts"].values():
                        if b_val is not None:
                            self.assertGreaterEqual(b_val, 5)
                            self.assertGreaterEqual(n - b_val, 5)

        # Verify 2D row/col complementary suppression AND suppressed-division protection
        for tname, tbl in agg["slices_2d_division"].items():
            cells = tbl["cells"]
            rows = sorted({c["row"] for c in cells})
            cols = sorted({c["col"] for c in cells})
            by_rc = {(c["row"], c["col"]): c for c in cells}
            for r in rows:
                hidden = [c for c in cols if by_rc[(r, c)]["suppressed"]]
                self.assertNotEqual(len(hidden), 1, msg=f"{tname} row {r} single hidden cell")
                if r in ("DivSmall", "DivMed"):
                    # 1D-suppressed division must not be recoverable by summing its 2D cells
                    self.assertTrue(len(hidden) >= 1)
            for c in cols:
                hidden = [r for r in rows if by_rc[(r, c)]["suppressed"]]
                self.assertNotEqual(len(hidden), 1, msg=f"{tname} col {c} single hidden cell")
            for cell in cells:
                if cell["suppressed"]:
                    self.assertIsNone(cell["count"])
                else:
                    self.assertGreaterEqual(cell["count"], 5)

    def test_contract_end_zero_and_above_k(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        # 0 contract ends -> count=0, suppressed=False
        at0, fr0, qr0, sr0 = _build_full_pipeline_inputs(contract_end_count=0)
        agg0 = compute_aggregates(
            at0, fr0, qr0, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr0
        )
        self.assertEqual(agg0["contract_ends_within_horizon"]["count"], 0)
        self.assertFalse(agg0["contract_ends_within_horizon"]["suppressed"])

        # 6 contract ends -> count=6, suppressed=False
        at6, fr6, qr6, sr6 = _build_full_pipeline_inputs(contract_end_count=6)
        agg6 = compute_aggregates(
            at6, fr6, qr6, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr6
        )
        self.assertEqual(agg6["contract_ends_within_horizon"]["count"], 6)
        self.assertFalse(agg6["contract_ends_within_horizon"]["suppressed"])

    def test_funnel_plot_and_driver_themes_full_mode(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        at, fr, qr, sr = _build_full_pipeline_inputs(small_div_size=3)
        agg = compute_aggregates(
            at, fr, qr, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr, suppress_aggregates=True
        )
        fp = agg["funnel_plot"]
        self.assertIsNotNone(fp)
        team_names = {t["org_unit_name"] for t in fp["teams"]}
        # SmallTeam (<5) and MedTeam1/MedTeam2 (complementary hidden with DivMed) must NOT leak
        self.assertNotIn("SmallTeam", team_names)
        self.assertIn("BigTeam1", team_names)
        self.assertIn("BigTeam2", team_names)
        for t in fp["teams"]:
            self.assertGreaterEqual(t["n"], 5)
            self.assertGreaterEqual(t["ci_high"], t["ci_low"])
        self.assertTrue(fp["control_limits"])

        # Driver themes: S1 and S2b each fired >= 5 and n - c >= 5
        themes = {t["signal_id"]: t for t in agg["driver_themes"]}
        self.assertFalse(themes["S1"]["suppressed"])
        self.assertFalse(themes["S2b"]["suppressed"])
        self.assertGreaterEqual(themes["S1"]["count"], 5)

    def test_replacement_cost_d32_commit_489cf8b_rules(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        # 1. All salaries present, DivSmall=3 triggers complementary suppression on DivMed
        at, fr, qr, sr = _build_full_pipeline_inputs(include_salaries="all", small_div_size=3)
        agg = compute_aggregates(
            at, fr, qr, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr, suppress_aggregates=True
        )
        rc = agg["replacement_cost"]
        self.assertTrue(rc["available"])
        self.assertEqual(rc["horizon_days"], 180)
        self.assertEqual(rc["annual_rate"], 0.15)
        self.assertEqual(rc["scenarios"], [20, 33, 100])
        self.assertEqual(rc["clamp_min_pct"], 0)
        self.assertEqual(rc["clamp_max_pct"], 300)
        self.assertEqual(rc["round_unit_krw"], 1_000_000)
        self.assertIn("CAP 2012", str(rc["scenario_citations"]))
        self.assertIn("Work Institute", str(rc["scenario_citations"]))
        self.assertIn("Gallup", str(rc["scenario_citations"]))

        # Scope strictly org and 1D division ONLY (no cost keys on teams/grade/job_family/tenure/2d)
        for dim_name, items in agg["slices_1d"].items():
            for item in items:
                self.assertNotIn("cost_base_krw", item, msg=f"{dim_name} leaked replacement cost")
        for tbl in agg["slices_2d_division"].values():
            for cell in tbl["cells"]:
                self.assertNotIn("cost_base_krw", cell)

        rc_divs = {d["division_name"]: d for d in rc["divisions"]}
        self.assertTrue(rc_divs["DivSmall"]["suppressed"])
        self.assertIsNone(rc_divs["DivSmall"]["cost_base_krw"])
        self.assertTrue(rc_divs["DivMed"]["suppressed"])
        self.assertIsNone(rc_divs["DivMed"]["cost_base_krw"])
        self.assertFalse(rc_divs["DivBig"]["suppressed"])
        self.assertEqual(rc_divs["DivBig"]["cost_base_krw"] % 1_000_000, 0)
        self.assertEqual(rc["org"]["cost_base_krw"] % 1_000_000, 0)

        # 2. Partial salaries -> "M of N" coverage reported
        at_p, fr_p, qr_p, sr_p = _build_full_pipeline_inputs(include_salaries="partial", small_div_size=5)
        agg_p = compute_aggregates(
            at_p, fr_p, qr_p, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr_p
        )
        rc_p = agg_p["replacement_cost"]
        self.assertTrue(rc_p["available"])
        self.assertLess(rc_p["salaried_count"], rc_p["scored_count"])
        self.assertEqual(rc_p["coverage_label"], f"{rc_p['salaried_count']} of {rc_p['scored_count']}")

        # 3. No salaries -> available=False with Korean notice
        at_n, fr_n, qr_n, sr_n = _build_full_pipeline_inputs(include_salaries="none", small_div_size=5)
        agg_n = compute_aggregates(
            at_n, fr_n, qr_n, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr_n
        )
        rc_n = agg_n["replacement_cost"]
        self.assertFalse(rc_n["available"])
        self.assertEqual(rc_n["notice"], "연봉 데이터가 없어 대체비용 시나리오를 표시하지 않습니다.")

    def test_fallback_mode_fr38_zero_risk_counts_and_model_free_metrics(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        at, fr, qr, sr = _build_full_pipeline_inputs(include_salaries="all", small_div_size=3)

        # Passing score_result in fallback_mode must fail
        with self.assertRaises(ValueError):
            compute_aggregates(
                at,
                fr,
                qr,
                as_of=datetime.date(2026, 4, 30),
                horizon_days=180,
                annual_rate=None,
                score_result=sr,
                fallback_mode=True,
            )

        agg_fb = compute_aggregates(
            at,
            fr,
            qr,
            as_of=datetime.date(2026, 4, 30),
            horizon_days=180,
            annual_rate=None,
            score_result=None,
            fallback_mode=True,
            suppress_aggregates=True,
        )
        self.assertTrue(agg_fb["fallback_mode"])
        self.assertIsNone(agg_fb["replacement_cost"])
        self.assertIsNone(agg_fb["funnel_plot"])
        self.assertIsNone(agg_fb["driver_themes"])
        self.assertIsNone(agg_fb["team_context_by_unit"])

        # ZERO risk counts / band counts / expected exits anywhere
        for items in agg_fb["slices_1d"].values():
            for item in items:
                self.assertNotIn("band_counts", item)
                self.assertNotIn("band_shares", item)
                self.assertNotIn("expected_exits", item)
                self.assertNotIn("expected_exit_rate", item)
        for tbl in agg_fb["slices_2d_division"].values():
            for cell in tbl["cells"]:
                self.assertNotIn("band_counts", cell)
                self.assertNotIn("expected_exits", cell)

        fbm = agg_fb["fallback_metrics"]
        self.assertIn("overtime_change_pct", fbm)
        self.assertIn("leave_use_ratio", fbm)
        self.assertIn("pay_band_position", fbm)
        self.assertIn("pay_band_position_distribution", fbm)
        self.assertIn("survey_means", fbm)

        # Survey means and model-free metrics respect k=5 hierarchy suppression
        team_ot = {x["key"]: x for x in fbm["overtime_change_pct"]["org_unit"]}
        self.assertTrue(team_ot["SmallTeam"]["suppressed"])
        self.assertIsNone(team_ot["SmallTeam"]["mean"])
        self.assertFalse(team_ot["BigTeam1"]["suppressed"])
        self.assertAlmostEqual(team_ot["BigTeam1"]["mean"], 100.0, places=6)

        team_sv = {x["key"]: x for x in fbm["survey_means"]["org_unit"]}
        self.assertTrue(team_sv["SmallTeam"]["suppressed"])
        self.assertIsNone(team_sv["SmallTeam"]["mean_z"])
        self.assertFalse(team_sv["BigTeam1"]["suppressed"])
        self.assertIsNotNone(team_sv["BigTeam1"]["mean_z"])

    def test_partial_salaried_division_below_5_triggers_complementary_suppression_and_no_survey_fallback(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        # DivSmall has 6 total employees (>=5 in headcount), but only 3 have salary (<5 salaried!)
        at, fr, qr, sr = _build_full_pipeline_inputs(include_salaries="all", small_div_size=6)
        div_small_ids = {
            e["employee_id"] for e in at["employees_current"] if e["division_name"] == "DivSmall"
        }
        # Strip salary from 3 of the 6 DivSmall employees (and from compensation rows)
        strip_ids = sorted(div_small_ids)[:3]
        for row in at["employees_current"]:
            if row["employee_id"] in strip_ids:
                row["base_annual_krw10k"] = None
        at["compensation"] = [r for r in at["compensation"] if r["employee_id"] not in strip_ids]

        agg = compute_aggregates(
            at, fr, qr, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr, suppress_aggregates=True
        )
        # Main 1D slice still shows DivSmall (n=6 >= 5)
        div_1d = {d["key"]: d for d in agg["slices_1d"]["division"]}
        self.assertFalse(div_1d["DivSmall"]["suppressed"])
        self.assertEqual(div_1d["DivSmall"]["count"], 6)

        # Replacement cost MUST hide DivSmall (3 salaried < 5) AND complementary-hide DivMed (20)!
        rc_divs = {d["division_name"]: d for d in agg["replacement_cost"]["divisions"]}
        self.assertTrue(rc_divs["DivSmall"]["suppressed"])
        self.assertIsNone(rc_divs["DivSmall"]["cost_base_krw"])
        self.assertTrue(rc_divs["DivMed"]["suppressed"])
        self.assertIsNone(rc_divs["DivMed"]["cost_base_krw"])
        self.assertFalse(rc_divs["DivBig"]["suppressed"])

        # Fallback mode with empty surveys
        at_no_surv = dict(at)
        at_no_surv["surveys"] = []
        at_no_surv["survey_questions"] = []
        at_no_surv["survey_responses"] = []
        at_no_surv["survey_answers"] = []
        agg_fb = compute_aggregates(
            at_no_surv, fr, qr, as_of=datetime.date(2026, 4, 30), horizon_days=180, score_result=None, fallback_mode=True
        )
        self.assertFalse(agg_fb["fallback_metrics"]["survey_means"]["available"])

    def test_d33_default_hr_internal_unsuppressed_aggregates_and_operational_metrics(self) -> None:
        from hr_insight.aggregate import compute_aggregates

        at, fr, qr, sr = _build_full_pipeline_inputs(include_salaries="all", contract_end_count=2, small_div_size=3)
        agg = compute_aggregates(
            at, fr, qr, as_of=datetime.date(2026, 4, 30), horizon_days=180, annual_rate=0.15, score_result=sr
        )
        self.assertFalse(agg["suppression_enabled"])
        self.assertFalse(agg["contract_ends_within_horizon"]["suppressed"])
        self.assertEqual(agg["contract_ends_within_horizon"]["count"], 2)
        div_map = {d["key"]: d for d in agg["slices_1d"]["division"]}
        self.assertFalse(div_map["DivSmall"]["suppressed"])
        self.assertEqual(div_map["DivSmall"]["count"], 3)
        self.assertIsNotNone(div_map["DivSmall"]["band_counts"]["High"])
        team_names = {t["org_unit_name"] for t in agg["funnel_plot"]["teams"]}
        self.assertIn("SmallTeam", team_names)
        rc_divs = {d["division_name"]: d for d in agg["replacement_cost"]["divisions"]}
        self.assertFalse(rc_divs["DivSmall"]["suppressed"])
        self.assertIsNotNone(rc_divs["DivSmall"]["cost_base_krw"])
        self.assertIn("operational_metrics", agg)
        self.assertTrue(agg["operational_metrics"]["team_hr_heatmap"]["available"])
        self.assertIn("hr_employee_context", agg)
        self.assertEqual(len(agg["hr_employee_context"]), len(fr.employee_ids))


if __name__ == "__main__":
    unittest.main()
