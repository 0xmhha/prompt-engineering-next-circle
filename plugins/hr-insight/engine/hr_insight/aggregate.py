"""1D/division-2D aggregates, funnel plot math, operational HR infographics, D32 cost, D33 visibility, and fallback metrics."""

from __future__ import annotations

import datetime
import math
import statistics
from typing import Any, Mapping, Sequence

from pii_masker.generalizers import generalize_tenure_band
from pii_masker.suppress import (
    suppress_band_counts,
    suppress_counts_1d,
    suppress_hierarchy,
    suppress_table_2d,
)

from hr_insight.features import SIGNAL_REGISTRY, FeatureResult
from hr_insight.model import ProductionScoreResult
from hr_insight.quality import QualityResult, _classify_employment_type

_BANDS: tuple[str, ...] = ("High", "Medium", "Low")
_SIGNAL_KIND_BY_ID: dict[str, tuple[int, str]] = {
    spec.id: (idx, spec.kind) for idx, spec in enumerate(SIGNAL_REGISTRY)
}
_INVALID_SURVEY_STATUSES: frozenset[str] = frozenset(
    {"incomplete", "draft", "pending", "abandoned", "미응답", "미완료", "작성중"}
)
_EXCLUDED_HEALTH_SURVEY_MARKERS: tuple[str, ...] = (
    "burnout",
    "stress",
    "wellbeing",
    "well-being",
    "well_being",
    "health",
    "mental",
    "번아웃",
    "스트레스",
    "웰빙",
    "건강",
    "정신건강",
    "피로",
)
_HIRE_REASONS: frozenset[str] = frozenset(
    {"신규입사", "입사", "초임", "hire", "new_hire", "initial", "onboarding"}
)
_COST_SCENARIO_SPECS: tuple[dict[str, Any], ...] = (
    {"pct": 20, "citation": "CAP 2012: median 21%, 20% under USD 50k"},
    {"pct": 33, "citation": "Work Institute 33%"},
    {"pct": 100, "citation": "Gallup 0.5–2 times salary"},
)


def poisson_binomial_ci(probs: Sequence[float], alpha: float = 0.05) -> tuple[float, float, float]:
    """Compute exact Poisson-binomial DP PMF returning (expected_count, ci_low, ci_high)."""
    f_alpha = float(alpha)
    if not math.isfinite(f_alpha) or f_alpha <= 0.0 or f_alpha >= 1.0:
        raise ValueError(f"alpha must be strictly between 0 and 1, got {alpha!r}")

    clean_probs: list[float] = []
    for p in probs:
        fp = float(p)
        if not math.isfinite(fp) or fp < 0.0 or fp > 1.0:
            raise ValueError(f"Probability must be finite in [0.0, 1.0], got {p!r}")
        clean_probs.append(fp)

    n = len(clean_probs)
    if n == 0:
        return (0.0, 0.0, 0.0)

    dp = [0.0] * (n + 1)
    dp[0] = 1.0
    for p in clean_probs:
        q = 1.0 - p
        for k in range(n, 0, -1):
            dp[k] = dp[k] * q + dp[k - 1] * p
        dp[0] *= q

    total_mass = sum(dp)
    if total_mass > 0.0:
        dp = [mass / total_mass for mass in dp]

    expected_count = float(sum(clean_probs))
    q_low = f_alpha / 2.0
    q_high = 1.0 - q_low

    cdf = 0.0
    ci_low = float(n)
    ci_high = float(n)
    found_low = False
    for k, mass in enumerate(dp):
        cdf += mass
        if not found_low and cdf + 1e-12 >= q_low:
            ci_low = float(k)
            found_low = True
        if cdf + 1e-12 >= q_high:
            ci_high = float(k)
            break

    return (expected_count, ci_low, ci_high)


def spiegelhalter_funnel_limits(org_rate: float, sizes: Sequence[int]) -> list[dict[str, float]]:
    """Compute binomial 95% and 99.8% Spiegelhalter (2005) funnel control limits clamped to [0, 1]."""
    p0 = float(org_rate)
    if not math.isfinite(p0) or p0 < 0.0 or p0 > 1.0:
        raise ValueError(f"org_rate must be in [0.0, 1.0], got {org_rate!r}")

    norm = statistics.NormalDist()
    z95 = norm.inv_cdf(0.975)
    z998 = norm.inv_cdf(0.999)

    limits: list[dict[str, float]] = []
    for raw_n in sizes:
        if isinstance(raw_n, bool) or int(raw_n) <= 0:
            raise ValueError(f"Funnel size must be a positive integer, got {raw_n!r}")
        n = int(raw_n)
        se = math.sqrt((p0 * (1.0 - p0)) / n)
        limits.append(
            {
                "n": n,
                "org_rate": p0,
                "low_95": max(0.0, min(1.0, p0 - z95 * se)),
                "high_95": max(0.0, min(1.0, p0 + z95 * se)),
                "low_998": max(0.0, min(1.0, p0 - z998 * se)),
                "high_998": max(0.0, min(1.0, p0 + z998 * se)),
            }
        )
    return limits


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fval = float(val)
        return fval if math.isfinite(fval) else None
    text = str(val).strip().replace(",", "")
    if not text:
        return None
    try:
        fval = float(text)
    except ValueError:
        return None
    return fval if math.isfinite(fval) else None


def _parse_date(val: Any) -> datetime.date | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, datetime.datetime):
        return val.date()
    if isinstance(val, datetime.date):
        return val
    text = str(val).strip().replace("/", "-")
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    if " " in text:
        text = text.split(" ", 1)[0]
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def _needs_complement(hidden_count: int, hidden_sum: int, k: int) -> bool:
    return hidden_count == 1 or (hidden_count > 0 and hidden_sum < k)


def _complete_1d_suppression(counts: Mapping[str, int], hidden: set[str], k: int) -> set[str]:
    hidden_sum = sum(counts[key] for key in hidden)
    while _needs_complement(len(hidden), hidden_sum, k):
        remaining = [key for key in counts if key not in hidden]
        if not remaining:
            break
        comp = min(remaining, key=lambda key: (counts[key], key))
        hidden.add(comp)
        hidden_sum += counts[comp]
    return hidden


def _suppress_1d_with_seeds(
    counts: Mapping[str, int],
    *,
    seeds: set[str] | None = None,
    k: int = 5,
    has_total: bool = True,
) -> set[str]:
    if not counts:
        return set()
    hidden = suppress_counts_1d(dict(counts), k=k, has_total=has_total)
    if seeds:
        hidden |= (set(seeds) & set(counts.keys()))
        if has_total:
            _complete_1d_suppression(counts, hidden, k)
    return hidden


def _band_counts_from_indices(indices: Sequence[int], bands: Sequence[str]) -> dict[str, int]:
    counts = {"High": 0, "Medium": 0, "Low": 0}
    for idx in indices:
        counts[bands[idx]] += 1
    return counts


def _protect_1d_band_counts(
    counts_by_key: Mapping[str, int],
    band_counts_by_key: Mapping[str, dict[str, int]],
    sup_keys: set[str],
    org_sup_bands: set[str],
    *,
    has_total: bool,
    k: int = 5,
) -> dict[str, set[str]]:
    """Enforce k=5, n-c<5, intra-unit complement, and cross-unit complement for band counts."""
    sup_bands: dict[str, set[str]] = {}
    for key, n in counts_by_key.items():
        if key in sup_keys:
            sup_bands[key] = set(_BANDS)
        else:
            sup_bands[key] = suppress_band_counts(n, band_counts_by_key[key], k=k)

    if not counts_by_key:
        return sup_bands

    changed = True
    while changed:
        changed = False
        if has_total:
            for band in _BANDS:
                if band in org_sup_bands:
                    continue
                b_counts = {key: band_counts_by_key[key][band] for key in counts_by_key}
                hidden_b = {key for key in counts_by_key if band in sup_bands[key]}
                before = set(hidden_b)
                _complete_1d_suppression(b_counts, hidden_b, k)
                for key in hidden_b - before:
                    sup_bands[key].add(band)
                    changed = True
        for key, n in counts_by_key.items():
            if key in sup_keys:
                continue
            before_unit = set(sup_bands[key])
            _complete_1d_suppression(band_counts_by_key[key], sup_bands[key], k)
            if sup_bands[key] != before_unit:
                changed = True
    return sup_bands


def _protect_hierarchy_band_counts(
    children_counts: Mapping[str, Mapping[str, int]],
    div_bands: Mapping[str, dict[str, int]],
    team_bands: Mapping[tuple[str, str], dict[str, int]],
    org_bands: Mapping[str, int],
    n_org: int,
    sup_divs: set[str],
    sup_teams: set[tuple[str, str]],
    *,
    k: int = 5,
) -> tuple[set[str], dict[str, set[str]], dict[tuple[str, str], set[str]]]:
    """Fixed-point band suppression across org -> division -> org_unit."""
    has_root = n_org >= k
    org_sup_bands = suppress_band_counts(n_org, dict(org_bands), k=k) if has_root else set(_BANDS)
    div_sup_bands: dict[str, set[str]] = {
        div: (set(_BANDS) if div in sup_divs else suppress_band_counts(sum(teams.values()), div_bands[div], k=k))
        for div, teams in children_counts.items()
    }
    team_sup_bands: dict[tuple[str, str], set[str]] = {
        (div, team): (
            set(_BANDS)
            if (div, team) in sup_teams
            else suppress_band_counts(cnt, team_bands[(div, team)], k=k)
        )
        for div, teams in children_counts.items()
        for team, cnt in teams.items()
    }

    sorted_divs = sorted(children_counts)
    changed = True
    while changed:
        changed = False
        for band in _BANDS:
            # 1. Cross-level hierarchy protection for this band
            children_b = {
                div: {team: team_bands[(div, team)][band] for team in teams}
                for div, teams in children_counts.items()
            }
            div_tot_b = {div: div_bands[div][band] for div in sorted_divs}

            if has_root and band not in org_sup_bands:
                hidden_divs_b = [d for d in sorted_divs if band in div_sup_bands[d]]
                hsum = sum(div_tot_b[d] for d in hidden_divs_b)
                if _needs_complement(len(hidden_divs_b), hsum, k):
                    open_divs_b = [d for d in sorted_divs if band not in div_sup_bands[d]]
                    if open_divs_b:
                        comp_d = min(open_divs_b, key=lambda d: (div_tot_b[d], d))
                        div_sup_bands[comp_d].add(band)
                        changed = True

            for div in sorted_divs:
                tmap = children_b[div]
                hidden_t = [t for t in tmap if band in team_sup_bands[(div, t)]]
                open_t = [t for t in tmap if band not in team_sup_bands[(div, t)]]
                if band not in div_sup_bands[div]:
                    hsum = sum(tmap[t] for t in hidden_t)
                    if _needs_complement(len(hidden_t), hsum, k):
                        if open_t:
                            comp_t = min(open_t, key=lambda t: (tmap[t], t))
                            team_sup_bands[(div, comp_t)].add(band)
                            changed = True
                        else:
                            div_sup_bands[div].add(band)
                            changed = True
                elif has_root and band not in org_sup_bands and tmap and not hidden_t:
                    comp_t = min(open_t, key=lambda t: (tmap[t], t))
                    team_sup_bands[(div, comp_t)].add(band)
                    changed = True

            if has_root and band not in org_sup_bands:
                sup_div_set = [d for d in sorted_divs if band in div_sup_bands[d]]
                if sup_div_set:
                    hidden_under = [
                        (d, t)
                        for d in sup_div_set
                        for t in children_b[d]
                        if band in team_sup_bands[(d, t)]
                    ]
                    hsum = sum(children_b[d][t] for d, t in hidden_under)
                    if _needs_complement(len(hidden_under), hsum, k):
                        open_under = [
                            (d, t)
                            for d in sup_div_set
                            for t in children_b[d]
                            if band not in team_sup_bands[(d, t)]
                        ]
                        if open_under:
                            comp_d, comp_t = min(
                                open_under,
                                key=lambda dt: (children_b[dt[0]][dt[1]], dt[0], dt[1]),
                            )
                            team_sup_bands[(comp_d, comp_t)].add(band)
                            changed = True

        # 2. Intra-unit complement protection whenever a band became hidden
        for div in sorted_divs:
            if div not in sup_divs:
                before = set(div_sup_bands[div])
                _complete_1d_suppression(div_bands[div], div_sup_bands[div], k)
                if div_sup_bands[div] != before:
                    changed = True
            for team in children_counts[div]:
                if (div, team) not in sup_teams:
                    before = set(team_sup_bands[(div, team)])
                    _complete_1d_suppression(team_bands[(div, team)], team_sup_bands[(div, team)], k)
                    if team_sup_bands[(div, team)] != before:
                        changed = True

    return org_sup_bands, div_sup_bands, team_sup_bands


def _suppress_2d_with_marginals(
    matrix: dict[tuple[str, str], int],
    sup_rows_1d: set[str],
    sup_cols_1d: set[str],
    *,
    k: int = 5,
) -> set[tuple[str, str]]:
    """Run suppress_table_2d and ensure 1D-suppressed rows/cols cannot be summed from 2D cells."""
    if not matrix:
        return set()
    sup = suppress_table_2d(matrix, k=k)
    rows = sorted({r for r, _ in matrix})
    cols = sorted({c for _, c in matrix})

    changed = True
    while changed:
        changed = False
        # Prevent reconstructing a 1D-suppressed row or column from its 2D cells
        for r in rows:
            if r in sup_rows_1d:
                rcells = [(r, c) for c in cols if (r, c) in matrix]
                if rcells and not any(cell in sup for cell in rcells):
                    comp = min(rcells, key=lambda cell: (matrix[cell], cell))
                    sup.add(comp)
                    changed = True
        for c in cols:
            if c in sup_cols_1d:
                ccells = [(r, c) for r in rows if (r, c) in matrix]
                if ccells and not any(cell in sup for cell in ccells):
                    comp = min(ccells, key=lambda cell: (matrix[cell], cell))
                    sup.add(comp)
                    changed = True

        # Re-check 2D row/col complementary invariants
        for r in rows:
            rcells = sorted((r, c) for c in cols if (r, c) in matrix)
            hidden_in_row = [cell for cell in rcells if cell in sup]
            hsum = sum(matrix[cell] for cell in hidden_in_row)
            if _needs_complement(len(hidden_in_row), hsum, k):
                open_in_row = [cell for cell in rcells if cell not in sup]
                if open_in_row:
                    sup.add(min(open_in_row, key=lambda cell: (matrix[cell], cell)))
                    changed = True
        for c in cols:
            ccells = sorted((r, c) for r in rows if (r, c) in matrix)
            hidden_in_col = [cell for cell in ccells if cell in sup]
            hsum = sum(matrix[cell] for cell in hidden_in_col)
            if _needs_complement(len(hidden_in_col), hsum, k):
                open_in_col = [cell for cell in ccells if cell not in sup]
                if open_in_col:
                    sup.add(min(open_in_col, key=lambda cell: (matrix[cell], cell)))
                    changed = True
    return sup


def _format_slice_entry(
    key: str,
    indices: Sequence[int],
    suppressed: bool,
    *,
    fallback_mode: bool,
    probs: Sequence[float] | None,
    bands: Sequence[str] | None,
    sup_bands: set[str] | None,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    n = len(indices)
    entry: dict[str, Any] = {
        "key": key,
        "count": None if suppressed else n,
        "suppressed": suppressed,
    }
    if extra:
        entry.update(extra)

    if not fallback_mode:
        assert probs is not None and bands is not None
        if suppressed:
            entry["band_counts"] = {b: None for b in _BANDS}
            entry["band_shares"] = {b: None for b in _BANDS}
            entry["expected_exits"] = None
            entry["expected_exit_rate"] = None
        else:
            b_counts = _band_counts_from_indices(indices, bands)
            sb = sup_bands or set()
            entry["band_counts"] = {
                b: (None if b in sb else b_counts[b]) for b in _BANDS
            }
            entry["band_shares"] = {
                b: (None if b in sb else (b_counts[b] / n if n > 0 else 0.0)) for b in _BANDS
            }
            exp_exits = float(sum(probs[i] for i in indices))
            entry["expected_exits"] = exp_exits
            entry["expected_exit_rate"] = (exp_exits / n) if n > 0 else 0.0
    return entry


def _extract_salaried_krw10k(
    emp_rows: Sequence[Mapping[str, Any]],
    comp_rows: Sequence[Mapping[str, Any]],
    as_of: datetime.date,
) -> dict[str, float]:
    comp_by_emp: dict[str, list[Mapping[str, Any]]] = {}
    for row in comp_rows:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        eff = _parse_date(row.get("effective_from"))
        rec = _parse_date(row.get("recorded_at"))
        if eff is not None and eff > as_of:
            continue
        if rec is not None and rec > as_of:
            continue
        comp_by_emp.setdefault(eid, []).append(row)

    salaries: dict[str, float] = {}
    for emp in emp_rows:
        eid = str(emp.get("employee_id") or "").strip()
        if not eid:
            continue
        sal = _to_float(emp.get("base_annual_krw10k"))
        if sal is None:
            candidates = []
            for r in comp_by_emp.get(eid, []):
                bsal = _to_float(r.get("base_annual_krw10k"))
                if bsal is None:
                    continue
                eff_to = _parse_date(r.get("effective_to"))
                is_open = 1 if (eff_to is None or eff_to >= as_of) else 0
                reason = str(r.get("change_reason") or "").strip().lower()
                is_non_hire = 0 if reason in _HIRE_REASONS else 1
                eff = _parse_date(r.get("effective_from")) or datetime.date.min
                rec = _parse_date(r.get("recorded_at")) or datetime.date.min
                cid = str(r.get("comp_id") or "")
                candidates.append((is_open, is_non_hire, eff, rec, cid, bsal))
            if candidates:
                candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3], item[4]))
                sal = candidates[-1][5]
        if sal is not None and sal > 0.0:
            salaries[eid] = sal
    return salaries


_RATING_SCALE: dict[str, float] = {"S": 5.0, "A": 4.0, "B": 3.0, "C": 2.0, "D": 1.0}
_FINALIZED_STATUSES: frozenset[str] = frozenset(
    {"final", "finalized", "complete", "completed", "confirmed", "closed", "done", "approved", "확정", "완료", "최종", "승인"}
)
_PROMOTED_RESULTS: frozenset[str] = frozenset(
    {"승진", "promoted", "pass", "passed", "합격", "통과", "확정"}
)
_SURVEY_DIM_KO: dict[str, str] = {
    "manager": "관리자",
    "leadership": "리더십",
    "peer": "동료",
    "teamwork": "동료·협업",
    "engagement": "몰입",
    "satisfaction": "직무만족",
    "pay": "보상 인식",
    "compensation": "보상 인식",
    "pay_perception": "보상 인식",
    "vision": "비전",
    "growth": "성장",
    "career": "성장·경력",
    "wlb": "워라밸",
    "workload": "업무량·워라밸",
    "work_life_balance": "워라밸",
    "autonomy": "자율성",
    "enps": "추천 의향",
    "nps": "추천 의향",
    "recommend": "추천 의향",
}


def _parse_month_ym(val: Any) -> tuple[int, int] | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return (val.year, val.month)
    text = str(val).strip().replace("/", "-")
    if not text:
        return None
    if len(text) == 6 and text.isdigit():
        y, m = int(text[:4]), int(text[4:6])
        return (y, m) if 1 <= m <= 12 else None
    parts = text.split("-")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        y, m = int(parts[0]), int(parts[1])
        return (y, m) if 1 <= m <= 12 else None
    return None


def _parse_rating_num(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    f = _to_float(val)
    if f is not None and 0.0 < f <= 5.0:
        return f
    text = str(val).strip().upper()
    return _RATING_SCALE.get(text)


def _rating_bucket(val: float | None) -> str:
    if val is None:
        return "평가 없음"
    if val >= 4.0:
        return "4점 이상"
    if val >= 3.0:
        return "3~4점 미만"
    return "3점 미만"


def _percentile_rank(all_vals: Sequence[float], target: float) -> int:
    if not all_vals:
        return 50
    le_cnt = sum(1 for v in all_vals if v <= target)
    return max(0, min(100, int(round(100.0 * le_cnt / len(all_vals)))))


def _compute_operational_metrics(
    active_tables: Mapping[str, list[dict[str, Any]]],
    feature_result: FeatureResult,
    active_ids: Sequence[str],
    emp_rows_by_id: Mapping[str, Mapping[str, Any]],
    emp_div_team: Mapping[str, tuple[str, str]],
    *,
    as_of: datetime.date,
    fallback_mode: bool,
    score_records_by_id: Mapping[str, Mapping[str, Any]],
    sup_teams: set[tuple[str, str]],
    suppress_aggregates: bool,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Compute aggregate operational HR infographics and local per-employee HR context."""
    active_set = set(active_ids)
    as_of_ym_idx = as_of.year * 12 + (as_of.month - 1)

    # 1. Attendance monthly: 12m trend + 6m per-employee average overtime
    month_ot: dict[tuple[int, int], list[float]] = {}
    month_late: dict[tuple[int, int], int] = {}
    emp_ot_m6: dict[str, list[float]] = {}
    for row in active_tables.get("attendance_monthly") or ():
        eid = str(row.get("employee_id") or "").strip()
        if eid not in active_set:
            continue
        ym = _parse_month_ym(row.get("pay_month"))
        if ym is None:
            continue
        ym_idx = ym[0] * 12 + (ym[1] - 1)
        if ym_idx > as_of_ym_idx:
            continue
        ot = _to_float(row.get("overtime_hours"))
        late = _to_float(row.get("late_count"))
        if (as_of_ym_idx - 11) <= ym_idx <= as_of_ym_idx:
            if ot is not None:
                month_ot.setdefault(ym, []).append(ot)
            if late is not None and late > 0:
                month_late[ym] = month_late.get(ym, 0) + int(round(late))
        if (as_of_ym_idx - 5) <= ym_idx <= as_of_ym_idx and ot is not None:
            emp_ot_m6.setdefault(eid, []).append(ot)

    monthly_overtime_trend: list[dict[str, Any]] = []
    for ym in sorted(month_ot):
        vals = month_ot[ym]
        if suppress_aggregates and len(vals) < 5:
            continue
        monthly_overtime_trend.append(
            {
                "month": f"{ym[0]:04d}-{ym[1]:02d}",
                "observed_count": len(vals),
                "mean_overtime_hours": round(sum(vals) / len(vals), 2),
                "total_late_count": int(month_late.get(ym, 0)),
            }
        )

    # 2. Months since last raise (compensation) & last promotion (promotion_reviews)
    emp_last_raise: dict[str, datetime.date] = {}
    for row in active_tables.get("compensation") or ():
        eid = str(row.get("employee_id") or "").strip()
        if eid not in active_set:
            continue
        eff = _parse_date(row.get("effective_from"))
        rec = _parse_date(row.get("recorded_at"))
        if eff is None or eff > as_of or (rec is not None and rec > as_of):
            continue
        reason = str(row.get("change_reason") or "").strip().lower()
        chg_pct = _to_float(row.get("change_pct"))
        if reason in _HIRE_REASONS:
            continue
        if chg_pct is not None and chg_pct <= 0.0:
            continue
        prev = emp_last_raise.get(eid)
        if prev is None or eff > prev:
            emp_last_raise[eid] = eff

    emp_last_promo: dict[str, datetime.date] = {}
    for row in active_tables.get("promotion_reviews") or ():
        eid = str(row.get("employee_id") or "").strip()
        if eid not in active_set:
            continue
        dec = _parse_date(row.get("decided_at"))
        if dec is None or dec > as_of:
            continue
        res_txt = str(row.get("result") or "").strip().lower()
        if res_txt in _PROMOTED_RESULTS:
            prev = emp_last_promo.get(eid)
            if prev is None or dec > prev:
                emp_last_promo[eid] = dec

    # 3. Latest finalized performance rating (1..5)
    emp_latest_rev: dict[str, tuple[datetime.date, float]] = {}
    for row in active_tables.get("performance_reviews") or ():
        eid = str(row.get("employee_id") or "").strip()
        if eid not in active_set:
            continue
        fdate = _parse_date(row.get("finalized_at"))
        if fdate is not None and fdate > as_of:
            continue
        status_txt = str(row.get("status") or "").strip().lower()
        if status_txt and status_txt not in _FINALIZED_STATUSES:
            continue
        rnum = _parse_rating_num(row.get("final_rating"))
        if rnum is None:
            rnum = _parse_rating_num(row.get("manager_rating"))
        if rnum is None:
            continue
        dt_key = fdate or datetime.date.min
        prev = emp_latest_rev.get(eid)
        if prev is None or dt_key >= prev[0]:
            emp_latest_rev[eid] = (dt_key, rnum)

    # 4. Latest closed non-health survey dimensions & per-employee 5-pt mean
    surveys_raw = active_tables.get("surveys") or []
    questions_raw = active_tables.get("survey_questions") or []
    responses_raw = active_tables.get("survey_responses") or []
    answers_raw = active_tables.get("survey_answers") or []

    closed_waves: list[tuple[datetime.date, str]] = []
    for srow in surveys_raw:
        sid = str(srow.get("survey_id") or "").strip()
        cdate = _parse_date(srow.get("closed_at"))
        if sid and cdate is not None and cdate <= as_of:
            closed_waves.append((cdate, sid))
    closed_waves.sort(key=lambda item: (item[0], item[1]))

    survey_dimensions: dict[str, Any] = {
        "available": False,
        "wave_id": None,
        "closed_at": None,
        "dimensions": [],
    }
    emp_survey_5pt: dict[str, list[float]] = {}

    if closed_waves and questions_raw and answers_raw:
        latest_date, latest_wave = closed_waves[-1]
        q_dim_map: dict[str, tuple[str, float]] = {}
        fallback_q_map: dict[str, tuple[str, float]] = {}
        for qrow in questions_raw:
            sid = str(qrow.get("survey_id") or "").strip()
            qid = str(qrow.get("question_id") or "").strip()
            raw_dim = str(qrow.get("dimension") or "").strip()
            dim_low = raw_dim.lower()
            if not qid or not raw_dim or any(m in dim_low for m in _EXCLUDED_HEALTH_SURVEY_MARKERS):
                continue
            s_max = _to_float(qrow.get("scale_max"))
            if s_max is None or s_max <= 0:
                s_max = 10.0 if ("enps" in dim_low or "nps" in dim_low or "추천" in dim_low) else 5.0
            if sid == latest_wave:
                q_dim_map[qid] = (raw_dim, float(s_max))
            elif not sid:
                fallback_q_map[qid] = (raw_dim, float(s_max))
        active_q_map = q_dim_map or fallback_q_map

        resp_meta: dict[str, tuple[str, str]] = {}
        for rrow in responses_raw:
            rid = str(rrow.get("response_id") or "").strip()
            sid = str(rrow.get("survey_id") or "").strip()
            eid = str(rrow.get("employee_id") or "").strip()
            status = str(rrow.get("status") or "").strip().lower()
            if rid and sid == latest_wave and status not in _INVALID_SURVEY_STATUSES:
                resp_meta[rid] = (sid, eid)

        dim_vals: dict[str, list[float]] = {}
        dim_emp_sets: dict[str, set[str]] = {}
        dim_scales: dict[str, float] = {}
        for arow in answers_raw:
            rid = str(arow.get("response_id") or "").strip()
            qid = str(arow.get("question_id") or "").strip()
            val = _to_float(arow.get("value"))
            if qid not in active_q_map or val is None:
                continue
            if rid in resp_meta:
                sid, resp_eid = resp_meta[rid]
                eid = str(arow.get("employee_id") or resp_eid).strip()
            else:
                sid = str(arow.get("survey_id") or "").strip()
                eid = str(arow.get("employee_id") or "").strip()
            if sid != latest_wave or eid not in active_set:
                continue
            raw_dim, s_max = active_q_map[qid]
            if val > s_max and val <= 10.0:
                s_max = 10.0
            dim_vals.setdefault(raw_dim, []).append(val)
            dim_emp_sets.setdefault(raw_dim, set()).add(eid)
            dim_scales[raw_dim] = max(dim_scales.get(raw_dim, s_max), s_max)
            if s_max <= 5.5:
                emp_survey_5pt.setdefault(eid, []).append(val)

        dim_list: list[dict[str, Any]] = []
        for raw_dim in sorted(dim_vals):
            vals = dim_vals[raw_dim]
            n_resp = len(dim_emp_sets.get(raw_dim, set()))
            if suppress_aggregates and n_resp < 5:
                continue
            dim_low = raw_dim.lower().strip()
            label_ko = _SURVEY_DIM_KO.get(dim_low, raw_dim)
            dim_list.append(
                {
                    "dimension": raw_dim,
                    "label_ko": label_ko,
                    "mean": round(sum(vals) / len(vals), 2),
                    "max_scale": int(round(dim_scales.get(raw_dim, 5.0))),
                    "respondents": n_resp,
                }
            )
        if dim_list:
            survey_dimensions = {
                "available": True,
                "wave_id": latest_wave,
                "closed_at": latest_date.isoformat(),
                "dimensions": dim_list,
            }

    # 5. Assemble per-employee metrics (local HR context + team aggregation)
    hr_employee_context: dict[str, dict[str, Any]] = {}
    metric_ids = (
        "overtime_m6",
        "months_since_raise",
        "months_since_promotion",
        "pay_band_position",
        "leave_use_ratio",
        "recent_rating",
        "survey_score",
    )
    all_metric_vals: dict[str, list[float]] = {m: [] for m in metric_ids}
    team_metric_vals: dict[tuple[str, str], dict[str, list[float]]] = {}
    team_members: dict[tuple[str, str], list[str]] = {}

    for eid in active_ids:
        erow = emp_rows_by_id.get(eid, {})
        dt_key = emp_div_team[eid]
        team_members.setdefault(dt_key, []).append(eid)
        tmap = team_metric_vals.setdefault(dt_key, {m: [] for m in metric_ids})

        hire_dt = _parse_date(erow.get("hire_date"))
        tenure_val = _to_float(erow.get("tenure_years"))
        if tenure_val is None and hire_dt is not None:
            tenure_val = max(0.0, (as_of - hire_dt).days / 365.25)

        ot_vals = emp_ot_m6.get(eid)
        ot_m6 = (sum(ot_vals) / len(ot_vals)) if ot_vals else None

        raise_dt = emp_last_raise.get(eid) or hire_dt
        m_raise = max(0.0, (as_of - raise_dt).days / 30.4375) if raise_dt is not None else None

        promo_dt = emp_last_promo.get(eid) or hire_dt
        m_promo = max(0.0, (as_of - promo_dt).days / 30.4375) if promo_dt is not None else None

        lc = feature_result.legal_context.get(eid) or {}
        pb_pos = _to_float(lc.get("pay_band_position"))
        lv_ratio = _to_float(lc.get("leave_use_ratio"))
        if lv_ratio is not None:
            lv_ratio = max(0.0, min(2.0, lv_ratio))

        r_val = emp_latest_rev[eid][1] if eid in emp_latest_rev else _parse_rating_num(erow.get("last_rating"))
        sv_vals = emp_survey_5pt.get(eid)
        sv_mean = (sum(sv_vals) / len(sv_vals)) if sv_vals else None

        emp_vals = {
            "overtime_m6": ot_m6,
            "months_since_raise": m_raise,
            "months_since_promotion": m_promo,
            "pay_band_position": pb_pos,
            "leave_use_ratio": lv_ratio,
            "recent_rating": r_val,
            "survey_score": sv_mean,
        }
        for mid, mval in emp_vals.items():
            if mval is not None:
                all_metric_vals[mid].append(mval)
                tmap[mid].append(mval)

        grade_disp = str(erow.get("grade_title") or erow.get("grade_level") or "").strip()
        hr_employee_context[eid] = {
            "grade_title": grade_disp or "-",
            "job_family": str(erow.get("job_family") or "").strip() or "-",
            "role_title": str(erow.get("role_title") or "").strip() or "-",
            "employment_type": str(erow.get("employment_type") or "").strip() or "-",
            "tenure_years": round(tenure_val, 1) if tenure_val is not None else None,
            "recent_rating": round(r_val, 2) if r_val is not None else None,
            "overtime_m6": round(ot_m6, 1) if ot_m6 is not None else None,
            "months_since_raise": round(m_raise, 1) if m_raise is not None else None,
            "months_since_promotion": round(m_promo, 1) if m_promo is not None else None,
            "pay_band_position": round(pb_pos, 3) if pb_pos is not None else None,
            "leave_use_ratio": round(lv_ratio, 3) if lv_ratio is not None else None,
            "survey_score": round(sv_mean, 2) if sv_mean is not None else None,
        }

    metric_specs = [
        {"id": "overtime_m6", "label_ko": "연장근로 / 월", "unit": "시간", "format": "hours", "higher_is_risk": True},
        {"id": "months_since_raise", "label_ko": "최근 인상 경과", "unit": "개월", "format": "months", "higher_is_risk": True},
        {"id": "months_since_promotion", "label_ko": "최근 승진 경과", "unit": "개월", "format": "months", "higher_is_risk": True},
        {"id": "pay_band_position", "label_ko": "보상 밴드 위치", "unit": "%", "format": "pct", "higher_is_risk": False},
        {"id": "leave_use_ratio", "label_ko": "연차 사용률", "unit": "%", "format": "pct", "higher_is_risk": False},
        {"id": "recent_rating", "label_ko": "최근 평가 / 5", "unit": "점", "format": "score5", "higher_is_risk": False},
        {"id": "survey_score", "label_ko": "설문 평균 / 5", "unit": "점", "format": "score5", "higher_is_risk": False},
    ]
    active_metric_specs = [ms for ms in metric_specs if all_metric_vals[ms["id"]]]

    org_baseline = {
        ms["id"]: {
            "mean": round(sum(all_metric_vals[ms["id"]]) / len(all_metric_vals[ms["id"]]), 3),
            "observed": len(all_metric_vals[ms["id"]]),
            "total": len(active_ids),
        }
        for ms in active_metric_specs
    }

    heatmap_teams: list[dict[str, Any]] = []
    for (div, team), eids in sorted(team_members.items()):
        if suppress_aggregates and (div, team) in sup_teams:
            continue
        tmap = team_metric_vals[(div, team)]
        cells: dict[str, dict[str, Any] | None] = {}
        for ms in active_metric_specs:
            mid = ms["id"]
            vals = tmap[mid]
            if not vals or (suppress_aggregates and len(vals) < 5):
                cells[mid] = None
            else:
                m_mean = sum(vals) / len(vals)
                cells[mid] = {
                    "mean": round(m_mean, 3),
                    "observed": len(vals),
                    "percentile": _percentile_rank(all_metric_vals[mid], m_mean),
                }

        b_counts: dict[str, int] | None = None
        exp_rate: float | None = None
        hp_total = 0
        hp_high = 0
        if not fallback_mode:
            b_counts = {"High": 0, "Medium": 0, "Low": 0}
            prob_sum = 0.0
            for eid in eids:
                rec = score_records_by_id.get(eid) or {}
                b = str(rec.get("band") or "Low")
                if b in b_counts:
                    b_counts[b] += 1
                prob_sum += float(rec.get("prob") or 0.0)
                rv = hr_employee_context[eid]["recent_rating"]
                if rv is not None and rv >= 4.0:
                    hp_total += 1
                    if b == "High":
                        hp_high += 1
            exp_rate = (prob_sum / len(eids)) if eids else 0.0
            if suppress_aggregates:
                b_counts = None

        heatmap_teams.append(
            {
                "division_name": div,
                "org_unit_name": team,
                "count": len(eids),
                "band_counts": b_counts,
                "expected_exit_rate": round(exp_rate, 6) if exp_rate is not None else None,
                "high_perf_count": None if suppress_aggregates else hp_total,
                "high_perf_high_risk": None if suppress_aggregates else hp_high,
                "cells": cells,
            }
        )

    if not fallback_mode:
        heatmap_teams.sort(
            key=lambda t: (-(t.get("expected_exit_rate") or 0.0), t["division_name"], t["org_unit_name"])
        )

    # 6. Band x Recent Rating matrix (full mode only, unsuppressed HR-internal only)
    band_rating_matrix: dict[str, Any] = {"available": False}
    if not fallback_mode and not suppress_aggregates and all_metric_vals["recent_rating"]:
        cols_r = ["4점 이상", "3~4점 미만", "3점 미만", "평가 없음"]
        rows_b = ["High", "Medium", "Low"]
        mat_counts: dict[str, dict[str, int]] = {b: {c: 0 for c in cols_r} for b in rows_b}
        for eid in active_ids:
            rec = score_records_by_id.get(eid) or {}
            b = str(rec.get("band") or "Low")
            if b not in mat_counts:
                continue
            col = _rating_bucket(hr_employee_context[eid]["recent_rating"])
            mat_counts[b][col] += 1
        band_rating_matrix = {
            "available": True,
            "rows": rows_b,
            "cols": cols_r,
            "counts": mat_counts,
            "row_totals": {b: sum(mat_counts[b].values()) for b in rows_b},
            "col_totals": {c: sum(mat_counts[b][c] for b in rows_b) for c in cols_r},
        }

    operational_metrics = {
        "team_hr_heatmap": {
            "available": bool(active_metric_specs and heatmap_teams),
            "metrics": active_metric_specs,
            "org_baseline": org_baseline,
            "teams": heatmap_teams,
        },
        "monthly_overtime_trend": monthly_overtime_trend,
        "survey_dimensions": survey_dimensions,
        "band_rating_matrix": band_rating_matrix,
    }
    return operational_metrics, hr_employee_context


def _compute_replacement_cost(
    score_records: Sequence[Mapping[str, Any]],
    sal_by_emp: Mapping[str, float],
    sup_divs: set[str],
    *,
    horizon_days: int,
    annual_rate: float | None,
    k: int = 5,
    suppress_aggregates: bool = False,
) -> dict[str, Any]:
    scored_count = len(score_records)
    salaried_records = [r for r in score_records if r["employee_id"] in sal_by_emp]
    salaried_count = len(salaried_records)

    base_meta: dict[str, Any] = {
        "horizon_days": horizon_days,
        "annual_rate": annual_rate,
        "scenarios": [spec["pct"] for spec in _COST_SCENARIO_SPECS],
        "scenario_citations": {str(spec["pct"]): spec["citation"] for spec in _COST_SCENARIO_SPECS},
        "scenario_specs": [dict(spec) for spec in _COST_SCENARIO_SPECS],
        "clamp_min_pct": 0,
        "clamp_max_pct": 300,
        "round_unit_krw": 1_000_000,
        "scored_count": scored_count,
        "salaried_count": salaried_count,
        "coverage_label": f"{salaried_count} of {scored_count}",
    }

    if salaried_count == 0:
        return {
            **base_meta,
            "available": False,
            "notice": "연봉 데이터가 없어 대체비용 시나리오를 표시하지 않습니다.",
            "org": None,
            "divisions": [],
        }

    if suppress_aggregates and salaried_count < k:
        return {
            **base_meta,
            "available": False,
            "notice": "연봉 보유 인원이 5명 미만이어서 대체비용 시나리오를 표시하지 않습니다.",
            "org": None,
            "divisions": [],
        }

    def _round_krw_million(raw_krw: float) -> int:
        return int(round(raw_krw / 1_000_000.0) * 1_000_000)

    org_raw_krw = sum(
        float(r["prob"]) * sal_by_emp[r["employee_id"]] * 10000.0
        for r in salaried_records
    )
    org_block = {
        "cost_base_krw": _round_krw_million(org_raw_krw),
        "salaried_count": salaried_count,
        "scored_count": scored_count,
        "suppressed": False,
    }

    all_divs = sorted({str(r["division_name"]) for r in score_records})
    div_scored_counts = {
        div: sum(1 for r in score_records if r["division_name"] == div) for div in all_divs
    }
    div_sal_records: dict[str, list[Mapping[str, Any]]] = {
        div: [r for r in salaried_records if r["division_name"] == div] for div in all_divs
    }
    div_sal_counts = {div: len(recs) for div, recs in div_sal_records.items()}

    if suppress_aggregates:
        sup_cost_divs = _suppress_1d_with_seeds(
            div_sal_counts,
            seeds=sup_divs,
            k=k,
            has_total=True,
        )
    else:
        sup_cost_divs = {div for div, cnt in div_sal_counts.items() if cnt == 0}

    divisions_out: list[dict[str, Any]] = []
    for div in all_divs:
        if div in sup_cost_divs:
            divisions_out.append(
                {
                    "division_name": div,
                    "suppressed": True,
                    "cost_base_krw": None,
                    "salaried_count": None,
                    "scored_count": None,
                }
            )
        else:
            raw_div_krw = sum(
                float(r["prob"]) * sal_by_emp[r["employee_id"]] * 10000.0
                for r in div_sal_records[div]
            )
            divisions_out.append(
                {
                    "division_name": div,
                    "suppressed": False,
                    "cost_base_krw": _round_krw_million(raw_div_krw),
                    "salaried_count": div_sal_counts[div],
                    "scored_count": div_scored_counts[div],
                }
            )

    notice = None if salaried_count == scored_count else f"{salaried_count} of {scored_count} employees with salary"
    return {
        **base_meta,
        "available": True,
        "notice": notice,
        "org": org_block,
        "divisions": divisions_out,
    }


def _compute_fallback_survey_means(
    active_tables: Mapping[str, list[dict[str, Any]]],
    active_ids: Sequence[str],
    emp_div_team: Mapping[str, tuple[str, str]],
    as_of: datetime.date,
    sup_divs: set[str],
    sup_teams: set[tuple[str, str]],
    *,
    k: int = 5,
    suppress_aggregates: bool = False,
) -> dict[str, Any]:
    surveys_raw = active_tables.get("surveys") or []
    questions_raw = active_tables.get("survey_questions") or []
    responses_raw = active_tables.get("survey_responses") or []
    answers_raw = active_tables.get("survey_answers") or []

    closed_waves: list[tuple[datetime.date, str]] = []
    for srow in surveys_raw:
        sid = str(srow.get("survey_id") or "").strip()
        cdate = _parse_date(srow.get("closed_at"))
        if sid and cdate is not None and cdate <= as_of:
            closed_waves.append((cdate, sid))
    closed_waves.sort(key=lambda item: (item[0], item[1]))

    if not closed_waves or not questions_raw or not answers_raw:
        return {"available": False, "org": None, "division": [], "org_unit": []}

    latest_date, latest_wave = closed_waves[-1]
    allowed_qids: set[str] = set()
    fallback_qids: set[str] = set()
    for qrow in questions_raw:
        sid = str(qrow.get("survey_id") or "").strip()
        qid = str(qrow.get("question_id") or "").strip()
        dim = str(qrow.get("dimension") or "").strip().lower()
        if not qid or any(marker in dim for marker in _EXCLUDED_HEALTH_SURVEY_MARKERS):
            continue
        if sid == latest_wave:
            allowed_qids.add(qid)
        elif not sid:
            fallback_qids.add(qid)
    valid_qids = allowed_qids or fallback_qids
    if not valid_qids:
        return {"available": False, "org": None, "division": [], "org_unit": []}

    resp_meta: dict[str, tuple[str, str]] = {}
    for rrow in responses_raw:
        rid = str(rrow.get("response_id") or "").strip()
        sid = str(rrow.get("survey_id") or "").strip()
        eid = str(rrow.get("employee_id") or "").strip()
        status = str(rrow.get("status") or "").strip().lower()
        if rid and sid == latest_wave and status not in _INVALID_SURVEY_STATUSES:
            resp_meta[rid] = (sid, eid)

    active_set = set(active_ids)
    item_vals: dict[str, list[float]] = {}
    parsed: list[tuple[str, str, float]] = []
    for arow in answers_raw:
        rid = str(arow.get("response_id") or "").strip()
        qid = str(arow.get("question_id") or "").strip()
        val = _to_float(arow.get("value"))
        if not qid or qid not in valid_qids or val is None:
            continue
        if rid in resp_meta:
            sid, resp_eid = resp_meta[rid]
            eid = str(arow.get("employee_id") or resp_eid).strip()
        else:
            sid = str(arow.get("survey_id") or "").strip()
            eid = str(arow.get("employee_id") or "").strip()
        if sid != latest_wave or eid not in active_set:
            continue
        parsed.append((qid, eid, val))
        item_vals.setdefault(qid, []).append(val)

    if not parsed:
        return {"available": False, "org": None, "division": [], "org_unit": []}

    item_stats: dict[str, tuple[float, float]] = {}
    for qid, vals in item_vals.items():
        mean_q = sum(vals) / len(vals)
        sd_q = statistics.stdev(vals) if len(vals) >= 2 else 0.0
        item_stats[qid] = (mean_q, sd_q)

    emp_z_list: dict[str, list[float]] = {}
    for qid, eid, val in parsed:
        mean_q, sd_q = item_stats[qid]
        z = (val - mean_q) / sd_q if sd_q > 0.0 else 0.0
        emp_z_list.setdefault(eid, []).append(z)

    emp_mean_z = {eid: sum(zs) / len(zs) for eid, zs in emp_z_list.items() if zs}
    org_vals = list(emp_mean_z.values())
    n_org_resp = len(org_vals)

    all_divs = sorted({div for div, _ in emp_div_team.values()})
    children_vals: dict[str, dict[str, list[float]]] = {div: {} for div in all_divs}
    for div, team in sorted(set(emp_div_team.values())):
        children_vals[div].setdefault(team, [])
    for eid, mz in emp_mean_z.items():
        div, team = emp_div_team[eid]
        children_vals[div][team].append(mz)

    children_counts = {
        div: {team: len(vals) for team, vals in tmap.items()}
        for div, tmap in children_vals.items()
    }
    has_root = (n_org_resp >= k) if suppress_aggregates else (n_org_resp > 0)
    if suppress_aggregates:
        sv_sup_divs, sv_sup_teams = suppress_hierarchy(children_counts, k=k, has_root_total=has_root)
        sv_sup_divs |= sup_divs
        sv_sup_teams |= sup_teams
        # Re-ensure hierarchy invariants after unioning headcount suppression
        changed = True
        while changed:
            changed = False
            div_tots = {d: sum(t.values()) for d, t in children_counts.items()}
            if has_root:
                before_d = set(sv_sup_divs)
                _complete_1d_suppression(div_tots, sv_sup_divs, k)
                if sv_sup_divs != before_d:
                    changed = True
            for d in sorted(children_counts):
                tcounts = children_counts[d]
                if d not in sv_sup_divs:
                    hidden_t = {t for t in tcounts if (d, t) in sv_sup_teams}
                    before_t = set(hidden_t)
                    _complete_1d_suppression(tcounts, hidden_t, k)
                    for t in hidden_t - before_t:
                        sv_sup_teams.add((d, t))
                        changed = True
                elif has_root and tcounts and not any((d, t) in sv_sup_teams for t in tcounts):
                    comp_t = min(tcounts, key=lambda t: (tcounts[t], t))
                    sv_sup_teams.add((d, comp_t))
                    changed = True
    else:
        sv_sup_divs = {d for d, tmap in children_counts.items() if sum(tmap.values()) == 0}
        sv_sup_teams = {
            (d, t) for d, tmap in children_counts.items() for t, cnt in tmap.items() if cnt == 0
        }

    org_out = {
        "n_respondents": None if not has_root else n_org_resp,
        "mean_z": None if not has_root else (sum(org_vals) / n_org_resp),
        "suppressed": not has_root,
    }
    div_out = []
    team_out = []
    for div in sorted(children_vals):
        dvals = [v for vals in children_vals[div].values() for v in vals]
        d_sup = div in sv_sup_divs
        div_out.append(
            {
                "key": div,
                "n_respondents": None if d_sup else len(dvals),
                "mean_z": None if d_sup else (sum(dvals) / len(dvals)),
                "suppressed": d_sup,
            }
        )
        for team in sorted(children_vals[div]):
            tvals = children_vals[div][team]
            t_sup = (div, team) in sv_sup_teams
            team_out.append(
                {
                    "key": team,
                    "division_name": div,
                    "org_unit_name": team,
                    "n_respondents": None if t_sup else len(tvals),
                    "mean_z": None if t_sup else (sum(tvals) / len(tvals)),
                    "suppressed": t_sup,
                }
            )

    return {
        "available": True,
        "latest_wave_id": latest_wave,
        "latest_closed_at": latest_date.isoformat(),
        "org": org_out,
        "division": div_out,
        "org_unit": team_out,
    }


def _compute_suppressed_metric_slices(
    metric_by_emp: Mapping[str, float | None],
    active_ids: Sequence[str],
    emp_attrs: Mapping[str, Mapping[str, str]],
    sup_divs: set[str],
    sup_teams: set[tuple[str, str]],
    sup_1d_by_dim: Mapping[str, set[str]],
    *,
    k: int = 5,
    suppress_aggregates: bool = False,
) -> dict[str, Any]:
    org_vals = [metric_by_emp[eid] for eid in active_ids if metric_by_emp.get(eid) is not None]
    org_clean = [float(v) for v in org_vals if v is not None]
    org_n = len(org_clean)
    has_root = (org_n >= k) if suppress_aggregates else (org_n > 0)

    # Hierarchy division -> org_unit
    all_divs = sorted({emp_attrs[eid]["division"] for eid in active_ids})
    div_team_vals: dict[str, dict[str, list[float]]] = {div: {} for div in all_divs}
    for eid in active_ids:
        a = emp_attrs[eid]
        div_team_vals[a["division"]].setdefault(a["org_unit"], [])
        val = metric_by_emp.get(eid)
        if val is not None:
            div_team_vals[a["division"]][a["org_unit"]].append(float(val))

    div_team_counts = {
        div: {team: len(vals) for team, vals in tmap.items()}
        for div, tmap in div_team_vals.items()
    }
    if suppress_aggregates:
        m_sup_divs, m_sup_teams = suppress_hierarchy(div_team_counts, k=k, has_root_total=has_root)
        m_sup_divs |= sup_divs
        m_sup_teams |= sup_teams
        changed = True
        while changed:
            changed = False
            div_tots = {d: sum(t.values()) for d, t in div_team_counts.items()}
            if has_root:
                before_d = set(m_sup_divs)
                _complete_1d_suppression(div_tots, m_sup_divs, k)
                if m_sup_divs != before_d:
                    changed = True
            for d in sorted(div_team_counts):
                tcounts = div_team_counts[d]
                if d not in m_sup_divs:
                    hidden_t = {t for t in tcounts if (d, t) in m_sup_teams}
                    before_t = set(hidden_t)
                    _complete_1d_suppression(tcounts, hidden_t, k)
                    for t in hidden_t - before_t:
                        m_sup_teams.add((d, t))
                        changed = True
                elif has_root and tcounts and not any((d, t) in m_sup_teams for t in tcounts):
                    comp_t = min(tcounts, key=lambda t: (tcounts[t], t))
                    m_sup_teams.add((d, comp_t))
                    changed = True
    else:
        m_sup_divs = {d for d, tmap in div_team_counts.items() if sum(tmap.values()) == 0}
        m_sup_teams = {
            (d, t) for d, tmap in div_team_counts.items() for t, cnt in tmap.items() if cnt == 0
        }

    def _stat_row(key: str, vals: Sequence[float], suppressed: bool, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
        row: dict[str, Any] = {
            "key": key,
            "count": None if suppressed else len(vals),
            "mean": None if suppressed else (sum(vals) / len(vals)),
            "median": None if suppressed else float(statistics.median(vals)),
            "suppressed": suppressed,
        }
        if extra:
            row.update(extra)
        return row

    div_rows = []
    team_rows = []
    for div in sorted(div_team_vals):
        dvals = [v for vals in div_team_vals[div].values() for v in vals]
        div_rows.append(_stat_row(div, dvals, div in m_sup_divs))
        for team in sorted(div_team_vals[div]):
            tvals = div_team_vals[div][team]
            team_rows.append(
                _stat_row(
                    team,
                    tvals,
                    (div, team) in m_sup_teams,
                    extra={"division_name": div, "org_unit_name": team},
                )
            )

    out: dict[str, Any] = {
        "org": _stat_row("org", org_clean, not has_root),
        "division": div_rows,
        "org_unit": team_rows,
    }
    for dim in ("job_family", "grade", "tenure_band"):
        buckets: dict[str, list[float]] = {}
        for eid in active_ids:
            kval = emp_attrs[eid][dim]
            buckets.setdefault(kval, [])
            mval = metric_by_emp.get(eid)
            if mval is not None:
                buckets[kval].append(float(mval))
        bcounts = {key: len(vals) for key, vals in buckets.items()}
        if suppress_aggregates:
            sup_dim = _suppress_1d_with_seeds(
                bcounts,
                seeds=set(sup_1d_by_dim.get(dim, set())),
                k=k,
                has_total=has_root,
            )
        else:
            sup_dim = {key for key, cnt in bcounts.items() if cnt == 0}
        out[dim] = [_stat_row(key, buckets[key], key in sup_dim) for key in sorted(buckets)]
    return out


def compute_aggregates(
    active_tables: Mapping[str, list[dict[str, Any]]],
    feature_result: FeatureResult,
    quality_result: QualityResult,
    *,
    as_of: datetime.date,
    horizon_days: int,
    annual_rate: float | None = None,
    score_result: ProductionScoreResult | None = None,
    fallback_mode: bool = False,
    suppress_aggregates: bool = False,
) -> dict[str, Any]:
    """Precompute 1D/division-2D aggregates, funnel plot, operational metrics, D32 cost, or fallback metrics."""
    if fallback_mode and score_result is not None:
        raise ValueError("score_result must be None in fallback_mode (FR-31).")
    if not fallback_mode and score_result is None:
        raise ValueError("score_result is required when fallback_mode=False.")

    k = 5
    emp_rows_by_id: dict[str, Mapping[str, Any]] = {}
    for row in active_tables.get("employees_current") or []:
        eid = str(row.get("employee_id") or "").strip()
        if eid and eid not in emp_rows_by_id:
            emp_rows_by_id[eid] = row

    active_ids = list(feature_result.employee_ids)
    n_active = len(active_ids)

    # Map each active employee index -> slice attributes
    emp_attrs: dict[str, dict[str, str]] = {}
    emp_div_team: dict[str, tuple[str, str]] = {}
    for eid in active_ids:
        erow = emp_rows_by_id.get(eid, {})
        div = str(erow.get("division_name") or "").strip() or "미지정"
        team = str(erow.get("org_unit_name") or "").strip() or "미지정"
        jf = str(erow.get("job_family") or "").strip() or "미지정"
        grade = str(erow.get("grade_level") or erow.get("grade_title") or "").strip() or "미지정"
        tenure_val = _to_float(erow.get("tenure_years"))
        if tenure_val is None:
            hd = _parse_date(erow.get("hire_date"))
            if hd is not None:
                tenure_val = max(0.0, (as_of - hd).days / 365.25)
        tband = generalize_tenure_band(tenure_val) or "미지정"
        emp_attrs[eid] = {
            "division": div,
            "org_unit": team,
            "job_family": jf,
            "grade": grade,
            "tenure_band": tband,
        }
        emp_div_team[eid] = (div, team)

    # FR-9 separate contract ends within horizon
    horizon_end = as_of + datetime.timedelta(days=int(horizon_days))
    contract_end_raw = 0
    for eid in active_ids:
        erow = emp_rows_by_id.get(eid, {})
        raw_etype = erow.get("employment_type")
        is_fixed = (
            _classify_employment_type(raw_etype) == "fixed_term"
            if raw_etype is not None and str(raw_etype).strip() != ""
            else True
        )
        end_dt = _parse_date(erow.get("contract_end_date"))
        if is_fixed and end_dt is not None and as_of < end_dt <= horizon_end:
            contract_end_raw += 1

    ce_suppressed = (
        suppress_aggregates
        and (
            (0 < contract_end_raw < k)
            or (contract_end_raw > 0 and n_active > 0 and (n_active - contract_end_raw) < k)
        )
    )
    contract_ends_summary = {
        "count": None if ce_suppressed else contract_end_raw,
        "suppressed": ce_suppressed,
        "horizon_days": int(horizon_days),
    }

    # Build index lists per attribute
    probs: list[float] | None = None
    bands: list[str] | None = None
    score_records_by_id: dict[str, Mapping[str, Any]] = {}
    if not fallback_mode:
        assert score_result is not None
        for rec in score_result.employee_records:
            score_records_by_id[str(rec["employee_id"])] = rec
        probs = [float(score_records_by_id[eid]["prob"]) for eid in active_ids]
        bands = [str(score_records_by_id[eid]["band"]) for eid in active_ids]

    all_indices = list(range(n_active))
    org_suppressed = suppress_aggregates and (0 < n_active < k)

    # Hierarchy counts: org -> division -> org_unit
    div_team_indices: dict[str, dict[str, list[int]]] = {}
    for idx, eid in enumerate(active_ids):
        div, team = emp_div_team[eid]
        div_team_indices.setdefault(div, {}).setdefault(team, []).append(idx)

    children_counts = {
        div: {team: len(idxs) for team, idxs in tmap.items()}
        for div, tmap in div_team_indices.items()
    }
    if suppress_aggregates:
        sup_divs, sup_teams = suppress_hierarchy(
            children_counts, k=k, has_root_total=(n_active >= k)
        )
    else:
        sup_divs, sup_teams = set(), set()

    # 1D dimension index buckets & suppression
    dim_buckets: dict[str, dict[str, list[int]]] = {}
    sup_1d_by_dim: dict[str, set[str]] = {}
    for dim in ("job_family", "grade", "tenure_band"):
        bmap: dict[str, list[int]] = {}
        for idx, eid in enumerate(active_ids):
            bmap.setdefault(emp_attrs[eid][dim], []).append(idx)
        dim_buckets[dim] = bmap
        dcounts = {key: len(idxs) for key, idxs in bmap.items()}
        if suppress_aggregates:
            sup_1d_by_dim[dim] = suppress_counts_1d(dcounts, k=k, has_total=(n_active >= k))
            if n_active < k:
                sup_1d_by_dim[dim] = set(dcounts.keys())
        else:
            sup_1d_by_dim[dim] = set()

    # Band suppression across hierarchy & 1D slices in full mode
    org_sup_bands: set[str] = set()
    div_sup_bands: dict[str, set[str]] = {}
    team_sup_bands: dict[tuple[str, str], set[str]] = {}
    dim_sup_bands: dict[str, dict[str, set[str]]] = {}

    if not fallback_mode and suppress_aggregates:
        assert bands is not None
        org_bands = _band_counts_from_indices(all_indices, bands)
        div_bands = {
            div: _band_counts_from_indices([i for idxs in tmap.values() for i in idxs], bands)
            for div, tmap in div_team_indices.items()
        }
        team_bands = {
            (div, team): _band_counts_from_indices(idxs, bands)
            for div, tmap in div_team_indices.items()
            for team, idxs in tmap.items()
        }
        org_sup_bands, div_sup_bands, team_sup_bands = _protect_hierarchy_band_counts(
            children_counts,
            div_bands,
            team_bands,
            org_bands,
            n_active,
            sup_divs,
            sup_teams,
            k=k,
        )
        for dim, bmap in dim_buckets.items():
            dcounts = {key: len(idxs) for key, idxs in bmap.items()}
            dbands = {key: _band_counts_from_indices(idxs, bands) for key, idxs in bmap.items()}
            dim_sup_bands[dim] = _protect_1d_band_counts(
                dcounts,
                dbands,
                sup_1d_by_dim[dim],
                org_sup_bands,
                has_total=(n_active >= k),
                k=k,
            )

    slices_1d: dict[str, list[dict[str, Any]]] = {
        "org": [
            _format_slice_entry(
                "org",
                all_indices,
                org_suppressed,
                fallback_mode=fallback_mode,
                probs=probs,
                bands=bands,
                sup_bands=org_sup_bands,
            )
        ],
        "division": [],
        "org_unit": [],
    }
    for div in sorted(div_team_indices):
        d_indices = [i for idxs in div_team_indices[div].values() for i in idxs]
        slices_1d["division"].append(
            _format_slice_entry(
                div,
                d_indices,
                div in sup_divs,
                fallback_mode=fallback_mode,
                probs=probs,
                bands=bands,
                sup_bands=div_sup_bands.get(div),
            )
        )
        for team in sorted(div_team_indices[div]):
            t_indices = div_team_indices[div][team]
            slices_1d["org_unit"].append(
                _format_slice_entry(
                    team,
                    t_indices,
                    (div, team) in sup_teams,
                    fallback_mode=fallback_mode,
                    probs=probs,
                    bands=bands,
                    sup_bands=team_sup_bands.get((div, team)),
                    extra={"division_name": div, "org_unit_name": team},
                )
            )
    for dim in ("job_family", "grade", "tenure_band"):
        bmap = dim_buckets[dim]
        slices_1d[dim] = [
            _format_slice_entry(
                key,
                bmap[key],
                key in sup_1d_by_dim[dim],
                fallback_mode=fallback_mode,
                probs=probs,
                bands=bands,
                sup_bands=dim_sup_bands.get(dim, {}).get(key),
            )
            for key in sorted(bmap)
        ]

    # Division-level 2D slices ONLY (NEVER 2D inside teams, FR-34)
    all_divs_sorted = sorted(div_team_indices.keys())
    slices_2d_division: dict[str, dict[str, Any]] = {}
    for col_dim in ("job_family", "grade", "tenure_band"):
        slice_name = f"division_x_{col_dim}"
        cols_sorted = sorted(dim_buckets[col_dim].keys())
        cell_indices: dict[tuple[str, str], list[int]] = {
            (r, c): [] for r in all_divs_sorted for c in cols_sorted
        }
        for idx, eid in enumerate(active_ids):
            a = emp_attrs[eid]
            cell_indices[(a["division"], a[col_dim])].append(idx)
        matrix = {rc: len(idxs) for rc, idxs in cell_indices.items()}
        if suppress_aggregates:
            sup_2d = _suppress_2d_with_marginals(
                matrix,
                sup_divs,
                sup_1d_by_dim[col_dim],
                k=k,
            )
        else:
            sup_2d = set()

        # In full mode under strict suppression, protect band counts inside open 2D cells and across rows/cols
        cell_sup_bands: dict[tuple[str, str], set[str]] = {}
        if not fallback_mode and suppress_aggregates:
            assert bands is not None
            cell_bands_map = {
                rc: _band_counts_from_indices(idxs, bands)
                for rc, idxs in cell_indices.items()
            }
            for rc, n_cell in matrix.items():
                if rc in sup_2d:
                    cell_sup_bands[rc] = set(_BANDS)
                else:
                    cell_sup_bands[rc] = suppress_band_counts(n_cell, cell_bands_map[rc], k=k)

            # Row/col band complementary protection to fixed point
            changed = True
            while changed:
                changed = False
                for band in _BANDS:
                    for r in all_divs_sorted:
                        if r in sup_divs or band in div_sup_bands.get(r, set()):
                            continue
                        rcells = [(r, c) for c in cols_sorted]
                        hidden_rc = [cell for cell in rcells if band in cell_sup_bands[cell]]
                        hsum = sum(cell_bands_map[cell][band] for cell in hidden_rc)
                        if _needs_complement(len(hidden_rc), hsum, k):
                            open_rc = [cell for cell in rcells if band not in cell_sup_bands[cell]]
                            if open_rc:
                                comp = min(open_rc, key=lambda cell: (cell_bands_map[cell][band], cell))
                                cell_sup_bands[comp].add(band)
                                changed = True
                    for c in cols_sorted:
                        if c in sup_1d_by_dim[col_dim] or band in dim_sup_bands.get(col_dim, {}).get(c, set()):
                            continue
                        ccells = [(r, c) for r in all_divs_sorted]
                        hidden_cc = [cell for cell in ccells if band in cell_sup_bands[cell]]
                        hsum = sum(cell_bands_map[cell][band] for cell in hidden_cc)
                        if _needs_complement(len(hidden_cc), hsum, k):
                            open_cc = [cell for cell in ccells if band not in cell_sup_bands[cell]]
                            if open_cc:
                                comp = min(open_cc, key=lambda cell: (cell_bands_map[cell][band], cell))
                                cell_sup_bands[comp].add(band)
                                changed = True
                for rc in matrix:
                    if rc not in sup_2d:
                        before = set(cell_sup_bands[rc])
                        _complete_1d_suppression(cell_bands_map[rc], cell_sup_bands[rc], k)
                        if cell_sup_bands[rc] != before:
                            changed = True

        cells_out: list[dict[str, Any]] = []
        for r in all_divs_sorted:
            for c in cols_sorted:
                rc = (r, c)
                idxs = cell_indices[rc]
                is_sup = rc in sup_2d
                cell_dict = _format_slice_entry(
                    f"{r}||{c}",
                    idxs,
                    is_sup,
                    fallback_mode=fallback_mode,
                    probs=probs,
                    bands=bands,
                    sup_bands=cell_sup_bands.get(rc),
                    extra={"row": r, "col": c},
                )
                cell_dict.pop("key", None)
                cells_out.append(cell_dict)

        slices_2d_division[slice_name] = {
            "row_dim": "division",
            "col_dim": col_dim,
            "rows": all_divs_sorted,
            "cols": cols_sorted,
            "cells": cells_out,
        }

    # Operational HR infographics + local HR per-employee context
    operational_metrics, hr_employee_context = _compute_operational_metrics(
        active_tables,
        feature_result,
        active_ids,
        emp_rows_by_id,
        emp_div_team,
        as_of=as_of,
        fallback_mode=fallback_mode,
        score_records_by_id=score_records_by_id,
        sup_teams=sup_teams,
        suppress_aggregates=suppress_aggregates,
    )

    # Mode-specific outputs
    if fallback_mode:
        ot_map = {eid: _to_float((feature_result.legal_context.get(eid) or {}).get("overtime_change_pct")) for eid in active_ids}
        lv_map = {eid: _to_float((feature_result.legal_context.get(eid) or {}).get("leave_use_ratio")) for eid in active_ids}
        pb_map = {eid: _to_float((feature_result.legal_context.get(eid) or {}).get("pay_band_position")) for eid in active_ids}

        pb_dist_counts = {"<0.25": 0, "0.25-0.50": 0, "0.50-0.75": 0, ">=0.75": 0}
        for eid in active_ids:
            pos = pb_map.get(eid)
            if pos is None:
                continue
            if pos < 0.25:
                pb_dist_counts["<0.25"] += 1
            elif pos < 0.50:
                pb_dist_counts["0.25-0.50"] += 1
            elif pos < 0.75:
                pb_dist_counts["0.50-0.75"] += 1
            else:
                pb_dist_counts[">=0.75"] += 1

        pb_tot = sum(pb_dist_counts.values())
        if suppress_aggregates:
            sup_pb_dist = (
                suppress_counts_1d(pb_dist_counts, k=k, has_total=(pb_tot >= k))
                if pb_tot >= k
                else set(pb_dist_counts.keys())
            )
        else:
            sup_pb_dist = set()
        pb_distribution = [
            {
                "bucket": bname,
                "count": None if bname in sup_pb_dist else pb_dist_counts[bname],
                "share": None if bname in sup_pb_dist else (pb_dist_counts[bname] / pb_tot if pb_tot > 0 else 0.0),
                "suppressed": bname in sup_pb_dist,
            }
            for bname in ("<0.25", "0.25-0.50", "0.50-0.75", ">=0.75")
        ]

        fallback_metrics = {
            "overtime_change_pct": _compute_suppressed_metric_slices(
                ot_map, active_ids, emp_attrs, sup_divs, sup_teams, sup_1d_by_dim, k=k, suppress_aggregates=suppress_aggregates
            ),
            "leave_use_ratio": _compute_suppressed_metric_slices(
                lv_map, active_ids, emp_attrs, sup_divs, sup_teams, sup_1d_by_dim, k=k, suppress_aggregates=suppress_aggregates
            ),
            "pay_band_position": _compute_suppressed_metric_slices(
                pb_map, active_ids, emp_attrs, sup_divs, sup_teams, sup_1d_by_dim, k=k, suppress_aggregates=suppress_aggregates
            ),
            "pay_band_position_distribution": pb_distribution,
            "survey_means": _compute_fallback_survey_means(
                active_tables, active_ids, emp_div_team, as_of, sup_divs, sup_teams, k=k, suppress_aggregates=suppress_aggregates
            ),
        }

        return {
            "fallback_mode": True,
            "suppression_enabled": bool(suppress_aggregates),
            "as_of_date": as_of.isoformat(),
            "horizon_days": int(horizon_days),
            "k_threshold": k,
            "active_count": None if org_suppressed else n_active,
            "active_count_suppressed": org_suppressed,
            "contract_ends_within_horizon": contract_ends_summary,
            "slices_1d": slices_1d,
            "slices_2d_division": slices_2d_division,
            "funnel_plot": None,
            "driver_themes": None,
            "replacement_cost": None,
            "team_context_by_unit": None,
            "fallback_metrics": fallback_metrics,
            "operational_metrics": operational_metrics,
            "hr_employee_context": None,
        }

    # Full mode outputs
    assert probs is not None and score_result is not None
    org_rate = float(sum(probs) / n_active) if n_active > 0 else 0.0

    # Funnel plot (all scored teams by default; teams >= k and unsuppressed under strict mode)
    funnel_teams: list[dict[str, Any]] = []
    team_sizes_for_curve: set[int] = {5, 10, 15, 20, 30, 50}
    for div in sorted(div_team_indices):
        for team in sorted(div_team_indices[div]):
            if suppress_aggregates and (div, team) in sup_teams:
                continue
            t_idxs = div_team_indices[div][team]
            t_n = len(t_idxs)
            if t_n == 0 or (suppress_aggregates and t_n < k):
                continue
            t_probs = [probs[i] for i in t_idxs]
            exp_cnt, ci_lo, ci_hi = poisson_binomial_ci(t_probs, alpha=0.05)
            team_sizes_for_curve.add(t_n)
            funnel_teams.append(
                {
                    "division_name": div,
                    "org_unit_name": team,
                    "n": t_n,
                    "expected_exits": exp_cnt,
                    "expected_exit_rate": exp_cnt / t_n,
                    "ci_low": ci_lo,
                    "ci_high": ci_hi,
                    "rate_ci_low": ci_lo / t_n,
                    "rate_ci_high": ci_hi / t_n,
                }
            )
    max_team_n = max((t["n"] for t in funnel_teams), default=30)
    min_curve_n = min([t["n"] for t in funnel_teams] + [k]) if not suppress_aggregates else k
    if min_curve_n < k:
        team_sizes_for_curve.add(max(1, min_curve_n))
    grid_sizes = sorted(
        {n for n in team_sizes_for_curve if n <= max(max_team_n, 50)}
        | {max(1, max_team_n)}
    )
    funnel_plot = {
        "org_rate": org_rate,
        "teams": funnel_teams,
        "suppressed_team_count": len(sup_teams) if suppress_aggregates else 0,
        "control_limits": spiegelhalter_funnel_limits(org_rate, grid_sizes),
    }

    # Org-wide driver themes (full counts by default; suppressed if strict and <5 or n-c<5)
    driver_counts: dict[str, int] = {}
    for rec in score_result.employee_records:
        seen_sigs: set[str] = set()
        for drv in rec.get("drivers") or ():
            sid = str(drv.get("signal_id") or "")
            if sid and sid not in seen_sigs:
                seen_sigs.add(sid)
                driver_counts[sid] = driver_counts.get(sid, 0) + 1

    driver_themes: list[dict[str, Any]] = []
    for sid, cnt in driver_counts.items():
        if cnt <= 0:
            continue
        is_sup = suppress_aggregates and ((cnt < k) or ((n_active - cnt) < k))
        _, kind = _SIGNAL_KIND_BY_ID.get(sid, (999, "context"))
        driver_themes.append(
            {
                "signal_id": sid,
                "kind": kind,
                "count": None if is_sup else cnt,
                "share": None if is_sup else (cnt / n_active if n_active > 0 else 0.0),
                "suppressed": is_sup,
            }
        )
    driver_themes.sort(
        key=lambda d: (
            1 if d["suppressed"] else 0,
            -(d["count"] or 0),
            _SIGNAL_KIND_BY_ID.get(d["signal_id"], (999, ""))[0],
        )
    )

    # Team context by unit for HR-only payload (FR-30, D33)
    team_context_by_unit: dict[str, dict[str, Any]] = {}
    for entry in slices_1d["org_unit"]:
        unit_name = str(entry["org_unit_name"])
        team_context_by_unit[unit_name] = {
            "org_unit_name": unit_name,
            "division_name": entry["division_name"],
            "size": entry["count"],
            "suppressed": entry["suppressed"],
            "band_counts": dict(entry["band_counts"]),
            "band_shares": dict(entry["band_shares"]),
            "expected_exit_rate": entry["expected_exit_rate"],
        }

    # D32 replacement cost (org + 1D division ONLY)
    emp_list = [emp_rows_by_id[eid] for eid in active_ids if eid in emp_rows_by_id]
    sal_by_emp = _extract_salaried_krw10k(
        emp_list,
        active_tables.get("compensation") or [],
        as_of,
    )
    replacement_cost = _compute_replacement_cost(
        score_result.employee_records,
        sal_by_emp,
        sup_divs,
        horizon_days=int(horizon_days),
        annual_rate=annual_rate if annual_rate is not None else score_result.annual_rate,
        k=k,
        suppress_aggregates=suppress_aggregates,
    )

    return {
        "fallback_mode": False,
        "suppression_enabled": bool(suppress_aggregates),
        "as_of_date": as_of.isoformat(),
        "horizon_days": int(horizon_days),
        "k_threshold": k,
        "active_count": None if org_suppressed else n_active,
        "active_count_suppressed": org_suppressed,
        "contract_ends_within_horizon": contract_ends_summary,
        "slices_1d": slices_1d,
        "slices_2d_division": slices_2d_division,
        "funnel_plot": funnel_plot,
        "driver_themes": driver_themes,
        "replacement_cost": replacement_cost,
        "team_context_by_unit": team_context_by_unit,
        "fallback_metrics": None,
        "operational_metrics": operational_metrics,
        "hr_employee_context": hr_employee_context,
    }
