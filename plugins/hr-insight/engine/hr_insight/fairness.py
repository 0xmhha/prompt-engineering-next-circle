"""FR-40 protected-attribute fairness audit (D33 HR-internal full visibility + optional k=5 suppression)."""

from __future__ import annotations

import datetime
import math
import statistics
from typing import Any, Mapping, Sequence

from pii_masker.generalizers import generalize_age_band, generalize_region


def _parse_date(value: Any) -> datetime.date | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    text = str(value).strip().replace("/", "-")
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


def _parse_month_index(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.year * 12 + (value.month - 1)
    text = str(value).strip().replace("/", "-")
    if not text:
        return None
    if len(text) == 6 and text.isdigit():
        y, m = int(text[:4]), int(text[4:6])
        return (y * 12 + (m - 1)) if 1 <= m <= 12 else None
    parts = text.split("-")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        y, m = int(parts[0]), int(parts[1])
        return (y * 12 + (m - 1)) if 1 <= m <= 12 else None
    return None


def _subtract_months(d: datetime.date, months: int) -> datetime.date:
    total = d.year * 12 + (d.month - 1) - months
    y, m0 = divmod(total, 12)
    m = m0 + 1
    next_first = datetime.date(y + 1, 1, 1) if m == 12 else datetime.date(y, m + 1, 1)
    max_day = (next_first - datetime.timedelta(days=1)).day
    return datetime.date(y, m, min(d.day, max_day))


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        return fval if math.isfinite(fval) else None
    try:
        fval = float(str(value).strip().replace(",", ""))
    except ValueError:
        return None
    return fval if math.isfinite(fval) else None


def _wilson_ci(events: int, n: int, z: float) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 0.0)
    p = events / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p)) / n + z2 / (4.0 * n * n))) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _katz_log_ratio_ci(
    h_g: int,
    n_g: int,
    h_ref: int,
    n_ref: int,
    z: float,
) -> tuple[float | None, float | None, float | None]:
    """Compute flag-rate ratio and finite 95% CI, handling zero-event cells safely."""
    r_g = h_g / n_g
    r_ref = h_ref / n_ref

    if r_ref == 0.0:
        if r_g == 0.0:
            return (1.0, None, None)
        return (None, None, None)

    ratio = r_g / r_ref
    if h_g == 0:
        # Haldane-Anscombe +0.5 continuity correction for finite upper bound when observed h_g == 0
        r_g_adj = (h_g + 0.5) / (n_g + 0.5)
        r_ref_adj = (h_ref + 0.5) / (n_ref + 0.5)
        se_adj = math.sqrt(
            (1.0 / (h_g + 0.5)) - (1.0 / (n_g + 0.5))
            + (1.0 / (h_ref + 0.5)) - (1.0 / (n_ref + 0.5))
        )
        hi = math.exp(math.log(r_g_adj / r_ref_adj) + z * se_adj)
        return (0.0, 0.0, hi)

    if h_g == n_g and h_ref == n_ref:
        return (1.0, 1.0, 1.0)

    var = max(0.0, (1.0 / h_g) - (1.0 / n_g) + (1.0 / h_ref) - (1.0 / n_ref))
    se = math.sqrt(var)
    log_rr = math.log(ratio)
    lo = math.exp(log_rr - z * se)
    hi = math.exp(log_rr + z * se)
    return (ratio, lo, hi)


def _evaluate_attribute(
    values_by_emp: Mapping[str, str | None],
    scored_ids: Sequence[str],
    band_by_emp_id: Mapping[str, str],
    *,
    k: int,
    z: float,
    suppress_small_groups: bool = False,
) -> dict[str, Any]:
    grouped_ids: dict[str, list[str]] = {}
    for eid in scored_ids:
        gval = values_by_emp.get(eid)
        if gval is None or str(gval).strip() == "":
            continue
        grouped_ids.setdefault(str(gval).strip(), []).append(eid)

    if len(grouped_ids) < 2:
        return {
            "present": True,
            "suppressed": True,
            "reason": "fewer_than_two_groups",
            "reference_group": None,
            "groups": None,
        }

    # Optional whole-attribute suppression (--strict-suppress): if ANY group < k, hide attribute
    if suppress_small_groups and any(len(eids) < k for eids in grouped_ids.values()):
        return {
            "present": True,
            "suppressed": True,
            "reason": "subgroup_below_k",
            "reference_group": None,
            "groups": None,
        }

    # Reference group = largest group (deterministic tie-break by group label)
    ref_group = min(grouped_ids.keys(), key=lambda g: (-len(grouped_ids[g]), g))
    ref_eids = grouped_ids[ref_group]
    n_ref = len(ref_eids)
    h_ref = sum(1 for eid in ref_eids if band_by_emp_id.get(eid) == "High")
    r_ref = h_ref / n_ref

    groups_out: dict[str, dict[str, Any]] = {}
    for g in sorted(grouped_ids):
        eids = grouped_ids[g]
        n_g = len(eids)
        h_g = sum(1 for eid in eids if band_by_emp_id.get(eid) == "High")
        r_g = h_g / n_g
        w_lo, w_hi = _wilson_ci(h_g, n_g, z)

        if g == ref_group:
            ratio: float | None = 1.0
            rr_lo: float | None = 1.0
            rr_hi: float | None = 1.0
            direction = "reference"
        else:
            ratio, rr_lo, rr_hi = _katz_log_ratio_ci(h_g, n_g, h_ref, n_ref, z)
            if r_g > r_ref:
                direction = "stigma_risk"
            elif r_g < r_ref:
                direction = "missed_support_risk"
            else:
                direction = "parity"

        groups_out[g] = {
            "n": n_g,
            "high_count": h_g,
            "high_rate": r_g,
            "rate_ci_low": w_lo,
            "rate_ci_high": w_hi,
            "is_reference": g == ref_group,
            "ratio": ratio,
            "ratio_ci_low": rr_lo,
            "ratio_ci_high": rr_hi,
            "direction": direction,
            "small_sample_caution": n_g < k,
        }

    return {
        "present": True,
        "suppressed": False,
        "reason": None,
        "reference_group": ref_group,
        "groups": groups_out,
    }


def run_fairness_audit(
    active_audit_tables: Mapping[str, list[dict[str, Any]]],
    active_employee_ids: Sequence[str],
    band_by_emp_id: Mapping[str, str],
    *,
    as_of: datetime.date,
    k: int = 5,
    suppress_small_groups: bool = False,
) -> dict[str, Any]:
    """Compute FR-40 High-band flag-rate ratios (unsuppressed with caution tags by default; k=5 if strict)."""
    if k < 1:
        raise ValueError(f"k must be >= 1, got {k!r}")

    scored_ids = [
        str(eid) for eid in active_employee_ids if str(eid) in band_by_emp_id
    ]
    z = statistics.NormalDist().inv_cdf(0.975)

    emp_audit: dict[str, Mapping[str, Any]] = {}
    for row in active_audit_tables.get("employees") or ():
        eid = str(row.get("employee_id") or "").strip()
        if eid:
            emp_audit[eid] = row

    cutoff_12m = _subtract_months(as_of, 12)
    as_of_ym = as_of.year * 12 + (as_of.month - 1)
    health_yes_ids: set[str] = set()

    hl_rows = active_audit_tables.get("health_leave_requests") or ()
    for row in hl_rows:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        dt = _parse_date(row.get("start_date")) or _parse_date(row.get("requested_at"))
        if dt is not None and cutoff_12m <= dt <= as_of:
            health_yes_ids.add(eid)

    sick_rows = active_audit_tables.get("attendance_sick_days") or ()
    for row in sick_rows:
        eid = str(row.get("employee_id") or "").strip()
        if not eid:
            continue
        m_idx = _parse_month_index(row.get("pay_month"))
        sd = _to_float(row.get("sick_days"))
        if (
            m_idx is not None
            and (as_of_ym - 11) <= m_idx <= as_of_ym
            and sd is not None
            and sd > 0.0
        ):
            health_yes_ids.add(eid)

    def _clean_text(val: Any) -> str | None:
        if val is None:
            return None
        text = str(val).strip()
        return text if text else None

    sex_vals: dict[str, str | None] = {}
    age_vals: dict[str, str | None] = {}
    nat_vals: dict[str, str | None] = {}
    mar_vals: dict[str, str | None] = {}
    reg_vals: dict[str, str | None] = {}
    hl_vals: dict[str, str | None] = {}

    for eid in scored_ids:
        erow = emp_audit.get(eid, {})
        sex_vals[eid] = _clean_text(erow.get("sex"))
        bday = erow.get("birth_date")
        age_raw = erow.get("age")
        if bday is not None and str(bday).strip() != "":
            age_vals[eid] = generalize_age_band(bday, as_of=as_of)
        elif age_raw is not None and str(age_raw).strip() != "":
            age_vals[eid] = generalize_age_band(age_raw, as_of=as_of)
        else:
            age_vals[eid] = None
        nat_vals[eid] = _clean_text(erow.get("nationality"))
        mar_vals[eid] = _clean_text(erow.get("marital_status"))
        reg_raw = erow.get("residence_district")
        if reg_raw is None:
            reg_raw = erow.get("residence_region")
        reg_vals[eid] = generalize_region(_clean_text(reg_raw))
        hl_vals[eid] = "yes" if eid in health_yes_ids else "no"

    attributes_out: dict[str, dict[str, Any]] = {}
    for attr_name, val_map in (
        ("sex", sex_vals),
        ("age_band", age_vals),
        ("nationality", nat_vals),
        ("marital_status", mar_vals),
        ("residence_region", reg_vals),
    ):
        if any(v is not None for v in val_map.values()):
            attributes_out[attr_name] = _evaluate_attribute(
                val_map,
                scored_ids,
                band_by_emp_id,
                k=k,
                z=z,
                suppress_small_groups=suppress_small_groups,
            )

    if (
        "health_leave_requests" in active_audit_tables
        or "attendance_sick_days" in active_audit_tables
    ) and scored_ids:
        attributes_out["health_leave_12m"] = _evaluate_attribute(
            hl_vals,
            scored_ids,
            band_by_emp_id,
            k=k,
            z=z,
            suppress_small_groups=suppress_small_groups,
        )

    return {
        "k_threshold": k,
        "suppression_enabled": bool(suppress_small_groups),
        "as_of_date": as_of.isoformat(),
        "scored_count": len(scored_ids),
        "attributes": attributes_out,
    }
