"""Self-contained Korean HR-only local operational dashboard renderer (FR-30, FR-37, FR-40, D33, D34)."""

from __future__ import annotations

import copy
import datetime
from typing import Any, Mapping

from pii_masker.generalizers import mask_name

from hr_insight.render.html_common import (
    SUPPRESSED_LABEL_KO,
    USAGE_LIMIT_KO,
    esc,
    format_count_with_share,
    format_heatmap_metric,
    heatmap_cell_level,
    render_heatmap_legend_html,
    render_html_document,
    render_monthly_overtime_svg,
    render_survey_bars_html,
    theme_toggle_button_html,
)

_BAND_ORDER: dict[str, int] = {"High": 0, "Medium": 1, "Low": 2}
_BAND_KO: dict[str, str] = {"High": "상", "Medium": "중", "Low": "하"}
_BAND_CHIP_CLS: dict[str, str] = {
    "High": "chip-high",
    "Medium": "chip-med",
    "Low": "chip-low",
}

_FAIRNESS_ATTR_ORDER: tuple[tuple[str, str], ...] = (
    ("sex", "성별"),
    ("age_band", "연령대"),
    ("nationality", "국적"),
    ("marital_status", "혼인여부"),
    ("residence_region", "거주지역 (광역)"),
    ("health_leave_12m", "최근 12개월 건강관련 휴가·병가"),
)

_DIRECTION_KO: dict[str, str] = {
    "reference": "기준 집단 (최대 인원)",
    "stigma_risk": "낙인 위험 (기준 집단 대비 높은 고위험 비율)",
    "missed_support_risk": "지원 누락 위험 (기준 집단 대비 낮은 고위험 비율)",
    "parity": "동등",
}


def _format_actual_value(val: Any) -> str:
    if val is None:
        return "해당 없음"
    if isinstance(val, bool):
        return "예" if val else "아니오"
    if isinstance(val, int):
        return f"{val:,}"
    if isinstance(val, float):
        if val.is_integer():
            return f"{int(val):,}"
        return f"{val:.2f}"
    if isinstance(val, Mapping):
        # Natural Korean formatting for known engine driver payloads
        if "trailing_3m_mean" in val and "prior_3m_mean" in val:
            t3 = float(val.get("trailing_3m_mean") or 0.0)
            p3 = float(val.get("prior_3m_mean") or 0.0)
            tm = val.get("team_median")
            tm_txt = f" · 팀 중앙값 {float(tm):.1f}시간" if tm is not None else ""
            return f"최근 3개월 월 {t3:.1f}시간 (이전 {p3:.1f}시간{tm_txt})"
        if "trailing_days" in val and "prior_days" in val:
            return f"최근 결근 {_format_actual_value(val.get('trailing_days'))}일 (이전 기간 {_format_actual_value(val.get('prior_days'))}일)"
        if "raise_pct" in val:
            parts_c = [f"최근 인상률 {_format_actual_value(val.get('raise_pct'))}%"]
            if val.get("peer_median") is not None:
                parts_c.append(f"직무 기준 {_format_actual_value(val.get('peer_median'))}%")
            if val.get("no_raise_24m"):
                parts_c.append("24개월 인상 공백")
            return ", ".join(parts_c)
        if "result" in val and "rating" in val:
            sa = " · 고성과자" if val.get("sa_bonus") else ""
            return f"승진 {val.get('result')} (평가 {val.get('rating')}{sa})"
        if "lead_changes_12m" in val:
            return f"최근 12개월 팀장 변경 {_format_actual_value(val.get('lead_changes_12m'))}회"
        if "team_exits_6m" in val:
            return f"최근 6개월 소속팀 이탈 {_format_actual_value(val.get('team_exits_6m'))}명"
        parts = []
        for k, v in val.items():
            if v is not None:
                parts.append(f"{k}={_format_actual_value(v)}")
        return ", ".join(parts) if parts else "해당 없음"
    return str(val)


def _rating_bucket_key(rating: float | None) -> str:
    if rating is None:
        return "missing"
    if rating >= 4.0:
        return "4"
    if rating >= 3.0:
        return "3"
    return "low"


def _lookup_team_context(
    division_name: str,
    org_unit_name: str,
    aggregates: Mapping[str, Any],
) -> dict[str, Any]:
    slices_1d = aggregates.get("slices_1d") or {}
    for entry in slices_1d.get("org_unit") or ():
        if (
            str(entry.get("division_name") or "") == division_name
            and str(entry.get("org_unit_name") or entry.get("key") or "") == org_unit_name
        ):
            sup = bool(entry.get("suppressed"))
            return {
                "division_name": division_name,
                "org_unit_name": org_unit_name,
                "suppressed": sup,
                "size": None if sup else entry.get("count"),
                "expected_exit_rate": None if sup else entry.get("expected_exit_rate"),
                "band_counts": {k: None for k in ("High", "Medium", "Low")}
                if sup
                else copy.deepcopy(entry.get("band_counts") or {}),
                "band_shares": {k: None for k in ("High", "Medium", "Low")}
                if sup
                else copy.deepcopy(entry.get("band_shares") or {}),
            }

    by_unit = (aggregates.get("team_context_by_unit") or {}).get(org_unit_name)
    if isinstance(by_unit, Mapping):
        sup = bool(by_unit.get("suppressed"))
        return {
            "division_name": str(by_unit.get("division_name") or division_name),
            "org_unit_name": org_unit_name,
            "suppressed": sup,
            "size": None if sup else by_unit.get("size"),
            "expected_exit_rate": None if sup else by_unit.get("expected_exit_rate"),
            "band_counts": {k: None for k in ("High", "Medium", "Low")}
            if sup
            else copy.deepcopy(by_unit.get("band_counts") or {}),
            "band_shares": {k: None for k in ("High", "Medium", "Low")}
            if sup
            else copy.deepcopy(by_unit.get("band_shares") or {}),
        }

    return {
        "division_name": division_name,
        "org_unit_name": org_unit_name,
        "suppressed": True,
        "size": None,
        "expected_exit_rate": None,
        "band_counts": {"High": None, "Medium": None, "Low": None},
        "band_shares": {"High": None, "Medium": None, "Low": None},
    }


def build_hr_payload(
    *,
    score_result: Any,
    aggregates: Mapping[str, Any],
    fairness_report: Mapping[str, Any] | None,
    phrases_config: Mapping[str, Any],
    as_of: datetime.date | str,
    purpose: str,
    gate_state: Any | None = None,
) -> dict[str, Any]:
    """Assemble deterministic canonical HR-only payload with D34 masked names (FR-30, FR-37, Acceptance 4)."""
    if bool(aggregates.get("fallback_mode")) or (
        gate_state is not None and getattr(gate_state, "mode", None) == "fallback"
    ):
        raise ValueError("HR-only payload cannot be built in fallback mode (FR-31).")
    if score_result is None:
        raise ValueError("score_result is required for HR-only payload.")
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValueError("purpose must be a non-empty string (FR-49).")

    as_of_str = as_of.isoformat() if isinstance(as_of, (datetime.date, datetime.datetime)) else str(as_of)
    drivers_tbl = phrases_config.get("drivers") or {}
    actions_tbl = phrases_config.get("actions") or {}
    emp_ctx_map = aggregates.get("hr_employee_context") or {}

    sorted_recs = sorted(
        score_result.employee_records,
        key=lambda r: (
            _BAND_ORDER.get(str(r.get("band")), 9),
            -float(r.get("score") or 0.0),
            str(r.get("employee_id") or ""),
        ),
    )

    employees_out: list[dict[str, Any]] = []
    for rank_idx, rec in enumerate(sorted_recs, start=1):
        eid = str(rec.get("employee_id") or "")
        # D34: strictly mask middle character(s) of every personal name; never store raw name
        masked = mask_name(rec.get("name"))
        div = str(rec.get("division_name") or "")
        team = str(rec.get("org_unit_name") or "")
        band = str(rec.get("band") or "Low")
        prob_bucket = str(rec.get("prob_bucket") or "")
        ectx = emp_ctx_map.get(eid) or {}

        assembled_drivers: list[dict[str, Any]] = []
        for drv in (rec.get("drivers") or ())[:3]:
            sid = str(drv.get("signal_id") or "")
            kind = str(drv.get("kind") or "context")
            actual_str = _format_actual_value(drv.get("actual_value"))
            ev_date = str(drv.get("event_date") or as_of_str)

            drv_cfg = drivers_tbl.get(sid) or {}
            action_id = str(drv_cfg.get("action_id") or drv.get("action_id") or sid)
            act_cfg = actions_tbl.get(action_id) or {}

            drv_title = str(drv_cfg.get("title") or sid)
            template = str(drv_cfg.get("template") or "{event_date} 기준 {actual_value}")
            drv_explanation = template.format(actual_value=actual_str, event_date=ev_date)
            act_title = str(act_cfg.get("title") or action_id)
            act_text = str(act_cfg.get("text") or "")

            assembled_drivers.append(
                {
                    "signal_id": sid,
                    "kind": kind,
                    "driver_title": drv_title,
                    "driver_explanation": drv_explanation,
                    "actual_value_display": actual_str,
                    "event_date": ev_date,
                    "action_id": action_id,
                    "action_title": act_title,
                    "action_text": act_text,
                }
            )

        team_ctx = _lookup_team_context(div, team, aggregates)
        recent_rating = ectx.get("recent_rating")
        employees_out.append(
            {
                "rank": rank_idx,
                "employee_id": eid,
                "name": masked,
                "masked_name": masked,
                "division_name": div,
                "org_unit_name": team,
                "grade_title": str(ectx.get("grade_title") or "-"),
                "job_family": str(ectx.get("job_family") or "-"),
                "role_title": str(ectx.get("role_title") or "-"),
                "employment_type": str(ectx.get("employment_type") or "-"),
                "tenure_years": ectx.get("tenure_years"),
                "recent_rating": recent_rating,
                "rating_bucket": _rating_bucket_key(recent_rating),
                "overtime_m6": ectx.get("overtime_m6"),
                "months_since_raise": ectx.get("months_since_raise"),
                "months_since_promotion": ectx.get("months_since_promotion"),
                "pay_band_position": ectx.get("pay_band_position"),
                "leave_use_ratio": ectx.get("leave_use_ratio"),
                "survey_score": ectx.get("survey_score"),
                "band": band,
                "band_ko": _BAND_KO.get(band, band),
                "prob_bucket": prob_bucket,
                "prob_label": f"{prob_bucket} (입력 이직률 기반 모델 추정 구간)",
                "drivers": assembled_drivers,
                "team_context": team_ctx,
            }
        )

    mode = str(getattr(gate_state, "mode", None) or ("dev" if score_result.not_validated_banner else "full"))
    holdout_status = str(
        getattr(gate_state, "holdout_status", None)
        or ("unvalidated" if score_result.not_validated_banner else "passed")
    )

    return {
        "scope": "hr_local_only",
        "name_masking": "middle_asterisk_v1",
        "suppression_enabled": bool(aggregates.get("suppression_enabled", False)),
        "as_of_date": as_of_str,
        "purpose": purpose.strip(),
        "mode": mode,
        "model_version": str(score_result.model_version),
        "model_family": str(score_result.model_family),
        "horizon_days": int(score_result.horizon_days),
        "annual_rate": float(score_result.annual_rate),
        "holdout_status": holdout_status,
        "not_validated_banner": bool(score_result.not_validated_banner),
        "survey_variant_active": bool(score_result.survey_variant_active),
        "band_counts": copy.deepcopy(score_result.band_assignment.counts),
        "scored_count": len(employees_out),
        "fairness_audit": copy.deepcopy(fairness_report) if fairness_report is not None else {"attributes": {}},
        "operational_metrics": copy.deepcopy(aggregates.get("operational_metrics")),
        "employees": employees_out,
    }


def _render_fairness_disclosure(fairness_audit: Mapping[str, Any] | None) -> str:
    attrs = (fairness_audit or {}).get("attributes") or {}
    blocks: list[str] = []
    for attr_key, attr_ko in _FAIRNESS_ATTR_ORDER:
        info = attrs.get(attr_key)
        if not isinstance(info, Mapping):
            blocks.append(
                f'<p class="meta-caption"><strong>{esc(attr_ko)}:</strong> 데이터 없음</p>'
            )
            continue

        if info.get("suppressed"):
            reason = str(info.get("reason") or "")
            reason_ko = (
                "비교 가능한 하위 집단이 2개 미만"
                if reason == "fewer_than_two_groups"
                else "억제됨 (5명 미만 집단 포함)"
            )
            blocks.append(
                f'<p class="meta-caption"><strong>{esc(attr_ko)}:</strong> '
                f'<span class="chip chip-sup">{esc(reason_ko)}</span></p>'
            )
            continue

        groups = info.get("groups") or {}
        rows_html: list[str] = []
        for gname, g in groups.items():
            rate = float(g.get("high_rate") or 0.0)
            r_lo = float(g.get("rate_ci_low") or 0.0)
            r_hi = float(g.get("rate_ci_high") or 0.0)
            ratio = g.get("ratio")
            rr_lo = g.get("ratio_ci_low")
            rr_hi = g.get("ratio_ci_high")
            ratio_str = (
                "-"
                if ratio is None
                else (
                    f"{float(ratio):.2f}x"
                    + (
                        f" ({float(rr_lo):.2f}–{float(rr_hi):.2f})"
                        if rr_lo is not None and rr_hi is not None
                        else ""
                    )
                )
            )
            direction_key = str(g.get("direction") or "")
            direction_ko = _DIRECTION_KO.get(direction_key, direction_key)
            ref_badge = ' <span class="chip chip-info">기준</span>' if g.get("is_reference") else ""
            caution_badge = (
                ' <span class="chip chip-caution">소표본 n&lt;5 · 해석 주의</span>'
                if g.get("small_sample_caution")
                else ""
            )
            rows_html.append(
                f"<tr><td>{esc(gname)}{ref_badge}{caution_badge}</td>"
                f'<td class="num">{int(g.get("n") or 0):,}명</td>'
                f'<td class="num">{int(g.get("high_count") or 0):,}명</td>'
                f'<td class="num">{rate * 100.0:.1f}% ({r_lo * 100.0:.1f}–{r_hi * 100.0:.1f}%)</td>'
                f'<td class="num">{esc(ratio_str)}</td>'
                f"<td>{esc(direction_ko)}</td></tr>"
            )
        blocks.append(
            f'<div style="margin-bottom:18px">'
            f'<h3 style="margin:6px 0 8px;font-size:13.5px;color:var(--ink)">{esc(attr_ko)}</h3>'
            '<div class="table-wrap"><table><thead><tr>'
            "<th>집단</th><th class='num'>인원</th><th class='num'>상(고위험) 인원</th>"
            "<th class='num'>고위험 비율 (95% 신뢰구간)</th><th class='num'>비율비 (95% 신뢰구간)</th>"
            "<th>방향성 해석</th>"
            "</tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table></div></div>"
        )

    return (
        '<details class="disclosure" id="fairness-audit">'
        "<summary>보호속성 공정성 점검 (위험 점수 미사용 · 사후 점검 전용)</summary>"
        '<div class="disclosure-body">'
        '<p class="section-desc">보호속성은 위험 점수 산출에 전혀 사용되지 않으며, 사후 공정성 점검 전용으로만 활용됩니다. '
        "인원이 5명 미만인 소표본 집단은 신뢰구간이 넓으므로 해석 시 주의가 필요합니다.</p>"
        f"{''.join(blocks)}"
        "</div></details>"
    )


def _render_team_overview_section(employees: list[Mapping[str, Any]]) -> str:
    team_map: dict[tuple[str, str], dict[str, Any]] = {}
    for emp in employees:
        div = str(emp.get("division_name") or "")
        team = str(emp.get("org_unit_name") or "")
        key = (div, team)
        rec = team_map.setdefault(
            key,
            {
                "division_name": div,
                "org_unit_name": team,
                "n": 0,
                "High": 0,
                "Medium": 0,
                "Low": 0,
                "ratings": [],
                "hp_total": 0,
                "hp_high": 0,
                "exp_rate": (emp.get("team_context") or {}).get("expected_exit_rate"),
            },
        )
        rec["n"] += 1
        b = str(emp.get("band") or "Low")
        if b in ("High", "Medium", "Low"):
            rec[b] += 1
        rv = emp.get("recent_rating")
        if rv is not None:
            fv = float(rv)
            rec["ratings"].append(fv)
            if fv >= 4.0:
                rec["hp_total"] += 1
                if b == "High":
                    rec["hp_high"] += 1

    sorted_teams = sorted(
        team_map.values(),
        key=lambda t: (-(t["High"] / t["n"] if t["n"] else 0.0), -t["High"], t["division_name"], t["org_unit_name"]),
    )

    rows: list[str] = []
    for t in sorted_teams:
        n = t["n"]
        h_pct = (t["High"] / n * 100.0) if n else 0.0
        m_pct = (t["Medium"] / n * 100.0) if n else 0.0
        l_pct = (t["Low"] / n * 100.0) if n else 0.0
        org_val = f"{t['division_name']}||{t['org_unit_name']}"
        if t["ratings"]:
            r_avg = sum(t["ratings"]) / len(t["ratings"])
            dot_left = max(0.0, min(100.0, (r_avg / 5.0) * 100.0))
            rating_cell = f'<span class="score-dot"><i style="left:{dot_left:.1f}%"></i></span>{r_avg:.1f}'
            hp_cell = f"{t['hp_high']} / {t['hp_total']}명"
        else:
            rating_cell = "–"
            hp_cell = "–"
        exp_r = t["exp_rate"]
        exp_str = f"{float(exp_r) * 100.0:.1f}%" if exp_r is not None else "–"

        rows.append(
            "<tr>"
            f'<td><button type="button" class="row-link" data-filter-org="{esc(org_val)}">{esc(t["org_unit_name"])}</button>'
            f'<span class="sub-text">{esc(t["division_name"])}</span></td>'
            f'<td class="num">{n:,}명</td>'
            '<td><div class="org-bars">'
            f'<span class="bar-high" style="width:{h_pct:.2f}%" tabindex="0" data-tip="상 {t["High"]}명 / {n}명 ({h_pct:.1f}%)"></span>'
            f'<span class="bar-med" style="width:{m_pct:.2f}%" tabindex="0" data-tip="중 {t["Medium"]}명 / {n}명 ({m_pct:.1f}%)"></span>'
            f'<span class="bar-low" style="width:{l_pct:.2f}%" tabindex="0" data-tip="하 {t["Low"]}명 / {n}명 ({l_pct:.1f}%)"></span>'
            "</div></td>"
            f'<td class="num"><strong style="color:var(--high-text)">{t["High"]}명</strong> / {n}명 · {h_pct:.1f}%</td>'
            f'<td class="num">{t["Medium"]}명 · {m_pct:.1f}%</td>'
            f'<td class="num">{esc(exp_str)}</td>'
            f'<td class="num">{rating_cell}</td>'
            f'<td class="num">{esc(hp_cell)}</td>'
            "</tr>"
        )

    return (
        '<section class="section-block no-top" id="team-overview">'
        '<div class="section-head">'
        '<h2 class="section-title">조직별 퇴사위험 · 직원 평가 현황</h2>'
        '<span class="meta-caption">팀명 클릭 시 하단 직원 목록을 해당 팀으로 즉시 필터링</span>'
        "</div>"
        '<div class="legend">'
        '<span class="legend-item"><i class="swatch swatch-high"></i>상 (고위험)</span>'
        '<span class="legend-item"><i class="swatch swatch-med"></i>중 (중위험)</span>'
        '<span class="legend-item"><i class="swatch swatch-low"></i>하 (저위험)</span>'
        "<span>막대: 조직 내 위험 구성비 · 평가 점: 최근 평가 평균 / 5점</span>"
        "</div>"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>조직</th><th class='num'>재직</th><th>퇴사위험 구성</th>"
        "<th class='num'>상 / 조직 인원</th><th class='num'>중</th>"
        "<th class='num'>기대 이직률</th><th class='num'>최근 평가 평균</th>"
        "<th class='num'>4점 이상 중 고위험</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></section>"
    )


def _render_matrix_and_dist_section(employees: list[Mapping[str, Any]]) -> str:
    n_tot = len(employees)
    b_cnt = {"High": 0, "Medium": 0, "Low": 0}
    cols = [("4", "4점 이상"), ("3", "3~4점 미만"), ("low", "3점 미만"), ("missing", "평가 없음")]
    mat: dict[str, dict[str, int]] = {b: {ck: 0 for ck, _ in cols} for b in ("High", "Medium", "Low")}

    for emp in employees:
        b = str(emp.get("band") or "Low")
        rk = str(emp.get("rating_bucket") or "missing")
        if b in b_cnt:
            b_cnt[b] += 1
            if rk in mat[b]:
                mat[b][rk] += 1

    h_pct = (b_cnt["High"] / n_tot * 100.0) if n_tot else 0.0
    m_pct = (b_cnt["Medium"] / n_tot * 100.0) if n_tot else 0.0
    l_pct = (b_cnt["Low"] / n_tot * 100.0) if n_tot else 0.0

    left_html = (
        "<div>"
        '<div class="section-head"><h2 class="section-title">퇴사위험 구간 분포</h2>'
        '<span class="meta-caption">구간 클릭 시 필터 적용</span></div>'
        '<div class="prop-stack">'
        f'<span class="bar-high" style="width:{h_pct:.2f}%" tabindex="0" data-tip="상 {b_cnt["High"]}명 ({h_pct:.1f}%)"></span>'
        f'<span class="bar-med" style="width:{m_pct:.2f}%" tabindex="0" data-tip="중 {b_cnt["Medium"]}명 ({m_pct:.1f}%)"></span>'
        f'<span class="bar-low" style="width:{l_pct:.2f}%" tabindex="0" data-tip="하 {b_cnt["Low"]}명 ({l_pct:.1f}%)"></span>'
        "</div>"
        f'<div class="metric-bar-row"><button type="button" class="row-link" data-filter-band="High">상 · {b_cnt["High"]}명</button>'
        f'<div class="metric-track"><i class="metric-fill-high" style="width:{h_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{h_pct:.1f}%</span></div>'
        f'<div class="metric-bar-row"><button type="button" class="row-link" data-filter-band="Medium">중 · {b_cnt["Medium"]}명</button>'
        f'<div class="metric-track"><i class="metric-fill-med" style="width:{m_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{m_pct:.1f}%</span></div>'
        f'<div class="metric-bar-row"><button type="button" class="row-link" data-filter-band="Low">하 · {b_cnt["Low"]}명</button>'
        f'<div class="metric-track"><i class="metric-fill-low" style="width:{l_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{l_pct:.1f}%</span></div>'
        "</div>"
    )

    m_head = "<th>퇴사위험 \\ 최근 평가</th>" + "".join(f"<th>{esc(lbl)}</th>" for _, lbl in cols) + "<th>합계</th>"
    m_rows: list[str] = []
    for b in ("High", "Medium", "Low"):
        b_ko = _BAND_KO[b]
        b_cls = _BAND_CHIP_CLS[b]
        tds = [f'<th><span class="chip {b_cls}">{esc(b_ko)}</span></th>']
        for ck, clbl in cols:
            v = mat[b][ck]
            risk_cls = " is-risk" if (b == "High" and ck == "4" and v > 0) else ""
            muted_cls = " zero-muted" if v == 0 else ""
            tds.append(
                f'<td><button type="button" class="matrix-cell-btn{risk_cls}{muted_cls}" '
                f'data-matrix-band="{esc(b)}" data-matrix-rating="{esc(ck)}" '
                f'aria-label="위험 {esc(b_ko)}, 평가 {esc(clbl)}, {v}명">'
                f"<strong>{v:,}</strong><small>명</small></button></td>"
            )
        tds.append(f'<td class="num"><strong>{b_cnt[b]:,}명</strong></td>')
        m_rows.append("<tr>" + "".join(tds) + "</tr>")

    right_html = (
        "<div>"
        '<div class="section-head"><h2 class="section-title">직원 평가 × 퇴사위험</h2>'
        '<span class="meta-caption">셀 클릭 시 해당 조건으로 직원 목록 필터링</span></div>'
        '<div class="table-wrap"><table class="matrix">'
        f"<thead><tr>{m_head}</tr></thead>"
        f"<tbody>{''.join(m_rows)}</tbody>"
        "</table></div></div>"
    )

    return f'<section class="section-block"><div class="grid-2">{left_html}{right_html}</div></section>'


def _render_employee_table_section(employees: list[Mapping[str, Any]]) -> str:
    rows_html: list[str] = []
    for emp in employees:
        eid = str(emp.get("employee_id") or "")
        masked = str(emp.get("masked_name") or emp.get("name") or "")
        div = str(emp.get("division_name") or "")
        team = str(emp.get("org_unit_name") or "")
        grade = str(emp.get("grade_title") or "-")
        tenure = emp.get("tenure_years")
        tenure_txt = f"근속 {float(tenure):.1f}년" if tenure is not None else ""
        band = str(emp.get("band") or "Low")
        band_ko = str(emp.get("band_ko") or _BAND_KO.get(band, band))
        chip_cls = _BAND_CHIP_CLS.get(band, "chip-low")
        prob_bucket = str(emp.get("prob_bucket") or "")
        rating = emp.get("recent_rating")
        rating_txt = f"{float(rating):.1f}" if rating is not None else "–"
        rating_bucket = str(emp.get("rating_bucket") or "missing")

        drivers = list(emp.get("drivers") or ())
        if drivers:
            drv_lines = "".join(
                f'<div><strong>{esc(d.get("driver_title", ""))}</strong> '
                f'<span style="color:var(--muted)">({esc(d.get("actual_value_display", ""))})</span></div>'
                for d in drivers
            )
            act_summary = " · ".join(
                str(d.get("action_title") or "") for d in drivers if d.get("action_title")
            )
        else:
            drv_lines = '<span class="zero-muted">활성화된 주요 위험 요인 없음</span>'
            act_summary = "정기 체크인 유지"

        search_hay = f"{eid} {masked} {div} {team} {grade}".casefold()
        org_key = f"{div}||{team}"

        rows_html.append(
            f'<tr class="emp-row" data-eid="{esc(eid)}" data-band="{esc(band)}" '
            f'data-org="{esc(org_key)}" data-rating="{esc(rating_bucket)}" '
            f'data-search="{esc(search_hay)}">'
            f'<td class="num">{int(emp.get("rank") or 0)}</td>'
            f'<td><button type="button" class="row-link" data-open-eid="{esc(eid)}">{esc(masked)}</button>'
            f'<span class="sub-text">{esc(eid)} · {esc(div)} / {esc(team)} · {esc(grade)}'
            f'{(" · " + esc(tenure_txt)) if tenure_txt else ""}</span></td>'
            f'<td><span class="chip {chip_cls}">{esc(band_ko)}</span>'
            f'<span class="sub-text">{esc(prob_bucket)}</span></td>'
            f'<td class="num">{esc(rating_txt)}</td>'
            f'<td class="reason-cell">{drv_lines}</td>'
            f'<td class="reason-cell">{esc(act_summary)}</td>'
            f'<td><button type="button" class="btn-quiet" data-open-eid="{esc(eid)}">상세</button></td>'
            "</tr>"
        )

    return (
        '<section class="section-block" id="individual-support-list">'
        '<div class="section-head">'
        '<h2 class="section-title">구성원별 지원 목록 (이름 마스킹 적용)</h2>'
        '<div class="topbar-actions">'
        '<span id="hr-csv-status" class="meta-caption" style="margin:0"></span>'
        '<button type="button" id="hr-export-csv" class="btn-quiet">현재 목록 CSV 내보내기</button>'
        "</div>"
        "</div>"
        '<div id="hr-active-filters" class="filter-status-bar" hidden></div>'
        '<p class="section-desc">이름은 가운데 글자가 마스킹(예: 홍*동)되어 표시되며 사번으로 정확히 식별합니다. '
        "표시된 확률 구간은 입력 연간 이직률 기반 모델 추정 구간(5%p 반올림)이며 통계적 신뢰구간이 아닙니다. "
        "행의 이름 또는 [상세]를 클릭하면 전체 권장 지원 조치와 소속 팀 맥락이 열립니다.</p>"
        '<div class="table-scroll"><table><thead><tr>'
        "<th class='num'>순위</th><th>직원 (마스킹) / 소속</th><th>위험 구간 · 추정확률</th>"
        "<th class='num'>최근 평가</th><th>주요 지원 요인 · 실제 값</th><th>권장 지원 방향</th><th>상세</th>"
        "</tr></thead><tbody id='hr-emp-tbody'>"
        + "".join(rows_html)
        + "</tbody></table></div></section>"
    )


def _render_operational_sections(operational_metrics: Mapping[str, Any] | None) -> str:
    if not isinstance(operational_metrics, Mapping):
        return ""
    blocks: list[str] = []

    hm = operational_metrics.get("team_hr_heatmap")
    if isinstance(hm, Mapping) and hm.get("available"):
        metrics = list(hm.get("metrics") or ())
        teams = list(hm.get("teams") or ())
        baseline = hm.get("org_baseline") or {}
        if metrics and teams:
            head_cells = ["<th>조직 / 인원</th>"] + [f"<th>{esc(ms['label_ko'])}</th>" for ms in metrics]
            rows_html: list[str] = []
            for t in teams:
                div = str(t.get("division_name") or "")
                team = str(t.get("org_unit_name") or "")
                cnt = int(t.get("count") or 0)
                org_val = f"{div}||{team}"
                cells = t.get("cells") or {}
                tds = [
                    f'<td><button type="button" class="row-link" data-filter-org="{esc(org_val)}">{esc(team)}</button>'
                    f'<span class="sub-text">{esc(div)} · {cnt:,}명</span></td>'
                ]
                for ms in metrics:
                    mid = str(ms["id"])
                    fmt = str(ms.get("format") or "")
                    c = cells.get(mid)
                    if not isinstance(c, Mapping):
                        tds.append('<td class="num zero-muted">–</td>')
                    else:
                        val_txt = format_heatmap_metric(c.get("mean"), fmt)
                        pct = int(c.get("percentile") or 50)
                        obs = int(c.get("observed") or 0)
                        b_txt = format_heatmap_metric((baseline.get(mid) or {}).get("mean"), fmt)
                        lvl = heatmap_cell_level(pct)
                        tip = (
                            f"{team} · {ms['label_ko']}: {val_txt}\n"
                            f"관측 {obs:,}/{cnt:,}명 · 전체 분포 {pct}백분위 (전사 평균 {b_txt})"
                        )
                        tds.append(
                            f'<td><button type="button" class="heatcell" data-heat="{lvl}" '
                            f'data-filter-org="{esc(org_val)}" data-tip="{esc(tip)}">{esc(val_txt)}</button></td>'
                        )
                rows_html.append("<tr>" + "".join(tds) + "</tr>")

            blocks.append(
                '<section class="section-block" id="hr-heatmap">'
                '<div class="section-head"><h2 class="section-title">조직별 HR 지표 히트맵</h2>'
                '<span class="meta-caption">셀 클릭 시 해당 팀으로 상단 필터 적용</span></div>'
                f"{render_heatmap_legend_html()}"
                '<div class="table-wrap"><table class="heatmap"><thead><tr>'
                + "".join(head_cells)
                + "</tr></thead><tbody>"
                + "".join(rows_html)
                + "</tbody></table></div></section>"
            )

    trend = list(operational_metrics.get("monthly_overtime_trend") or ())
    survey = operational_metrics.get("survey_dimensions")
    has_trend = bool(trend)
    has_survey = isinstance(survey, Mapping) and bool(survey.get("available"))
    if has_trend or has_survey:
        blocks.append(
            '<section class="section-block" id="hr-trends">'
            '<div class="grid-2">'
            '<div><div class="section-head"><h2 class="section-title">월별 연장근로 추이</h2>'
            '<span class="meta-caption">최근 12개월 재직자 평균</span></div>'
            f'<div class="svg-wrap">{render_monthly_overtime_svg(trend)}</div></div>'
            '<div><div class="section-head"><h2 class="section-title">최근 설문 차원별 응답</h2>'
            '<span class="meta-caption">척도 만점 대비 평균</span></div>'
            f"{render_survey_bars_html(survey)}</div>"
            "</div></section>"
        )

    return "".join(blocks)


_HR_INLINE_JS: str = r"""
(function() {
  var dataEl = document.getElementById("hr-insight-data");
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || "{}");
  var EMPS = DATA.employees || [];
  var EMP_BY_ID = {};
  for (var i = 0; i < EMPS.length; i++) EMP_BY_ID[String(EMPS[i].employee_id)] = EMPS[i];

  var orgSel = document.getElementById("hr-filter-org");
  var bandSel = document.getElementById("hr-filter-band");
  var ratingSel = document.getElementById("hr-filter-rating");
  var searchInp = document.getElementById("hr-filter-search");
  var resetBtn = document.getElementById("hr-filter-reset");
  var rows = document.querySelectorAll(".emp-row");
  var scopeEl = document.getElementById("hr-scope-counter");
  var activeFilterBar = document.getElementById("hr-active-filters");
  var kpiN = document.getElementById("kpi-selected");
  var kpiH = document.getElementById("kpi-high");
  var kpiHp = document.getElementById("kpi-hp-high");
  var kpiM = document.getElementById("kpi-med");

  var BAND_LABELS = { High: "상 (고위험)", Medium: "중 (중위험)", Low: "하 (저위험)" };
  var RATING_LABELS = { "4": "4점 이상", "3": "3~4점 미만", low: "3점 미만", missing: "평가 없음" };

  function fmtPctVal(v) {
    if (v === null || v === undefined) return "–";
    return (Number(v) * 100).toFixed(1) + "%";
  }

  function mk(tag, cls, txt) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (txt !== undefined && txt !== null) el.textContent = String(txt);
    return el;
  }

  function syncVisualStates(o, b, rt, q) {
    var mBtns = document.querySelectorAll("[data-matrix-band]");
    for (var i = 0; i < mBtns.length; i++) {
      var mb = mBtns[i].getAttribute("data-matrix-band");
      var mr = mBtns[i].getAttribute("data-matrix-rating");
      mBtns[i].classList.toggle("active", Boolean(b && rt && mb === b && mr === rt));
    }
    var bBtns = document.querySelectorAll("[data-filter-band]");
    for (var j = 0; j < bBtns.length; j++) {
      bBtns[j].classList.toggle("active", Boolean(b && bBtns[j].getAttribute("data-filter-band") === b));
    }
    var oBtns = document.querySelectorAll("[data-filter-org]");
    for (var k = 0; k < oBtns.length; k++) {
      var isMatch = Boolean(o && oBtns[k].getAttribute("data-filter-org") === o);
      oBtns[k].classList.toggle("active", isMatch);
      var tr = oBtns[k].closest ? oBtns[k].closest("tr") : null;
      if (tr && !oBtns[k].classList.contains("heatcell")) {
        tr.classList.toggle("row-highlight", isMatch);
      }
    }

    if (!activeFilterBar) return;
    while (activeFilterBar.firstChild) activeFilterBar.removeChild(activeFilterBar.firstChild);
    var parts = [];
    if (o) parts.push("조직: " + o.replace("||", " / "));
    if (b) parts.push("위험: " + (BAND_LABELS[b] || b));
    if (rt) parts.push("평가: " + (RATING_LABELS[rt] || rt));
    if (q) parts.push("검색: " + q);
    if (parts.length === 0) {
      activeFilterBar.hidden = true;
      return;
    }
    activeFilterBar.hidden = false;
    activeFilterBar.appendChild(mk("strong", "", "적용 중인 필터:"));
    for (var p = 0; p < parts.length; p++) {
      activeFilterBar.appendChild(mk("span", "chip chip-info", parts[p]));
    }
    var clr = mk("button", "btn-quiet", "필터 해제 (전체 보기)");
    clr.type = "button";
    clr.addEventListener("click", resetFilters);
    activeFilterBar.appendChild(clr);
  }

  function applyFilter() {
    var o = orgSel ? orgSel.value : "";
    var b = bandSel ? bandSel.value : "";
    var rt = ratingSel ? ratingSel.value : "";
    var q = searchInp ? String(searchInp.value || "").trim().toLowerCase() : "";

    var vis = 0, hi = 0, hpHi = 0, med = 0;
    for (var i = 0; i < rows.length; i++) {
      var tr = rows[i];
      var mOrg = !o || tr.getAttribute("data-org") === o;
      var mBand = !b || tr.getAttribute("data-band") === b;
      var mRt = !rt || tr.getAttribute("data-rating") === rt;
      var hay = String(tr.getAttribute("data-search") || "");
      var mQ = !q || hay.indexOf(q) !== -1;
      var show = mOrg && mBand && mRt && mQ;
      tr.style.display = show ? "" : "none";
      if (show) {
        vis++;
        var rb = tr.getAttribute("data-band");
        var rrt = tr.getAttribute("data-rating");
        if (rb === "High") {
          hi++;
          if (rrt === "4") hpHi++;
        } else if (rb === "Medium") {
          med++;
        }
      }
    }
    if (scopeEl) scopeEl.textContent = "선택 " + vis.toLocaleString("ko-KR") + "명 / 전체 " + rows.length.toLocaleString("ko-KR") + "명";
    if (kpiN) kpiN.textContent = vis.toLocaleString("ko-KR") + "명";
    if (kpiH) kpiH.textContent = hi.toLocaleString("ko-KR") + "명 (" + (vis ? (hi / vis * 100).toFixed(1) : "0.0") + "%)";
    if (kpiHp) kpiHp.textContent = hpHi.toLocaleString("ko-KR") + "명";
    if (kpiM) kpiM.textContent = med.toLocaleString("ko-KR") + "명 (" + (vis ? (med / vis * 100).toFixed(1) : "0.0") + "%)";
    syncVisualStates(o, b, rt, q);
  }

  function resetFilters() {
    if (orgSel) orgSel.value = "";
    if (bandSel) bandSel.value = "";
    if (ratingSel) ratingSel.value = "";
    if (searchInp) searchInp.value = "";
    applyFilter();
  }

  function scrollToList() {
    var listSec = document.getElementById("individual-support-list");
    if (listSec) listSec.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  if (orgSel) orgSel.addEventListener("change", applyFilter);
  if (bandSel) bandSel.addEventListener("change", applyFilter);
  if (ratingSel) ratingSel.addEventListener("change", applyFilter);
  if (searchInp) searchInp.addEventListener("input", applyFilter);
  if (resetBtn) resetBtn.addEventListener("click", resetFilters);

  document.addEventListener("click", function(ev) {
    var target = ev.target && ev.target.closest ? ev.target.closest("[data-filter-org],[data-filter-band],[data-matrix-band],[data-open-eid]") : null;
    if (!target) return;
    if (target.hasAttribute("data-filter-org")) {
      var nextOrg = target.getAttribute("data-filter-org") || "";
      if (orgSel) orgSel.value = (orgSel.value === nextOrg) ? "" : nextOrg;
      applyFilter();
      if (orgSel && orgSel.value) scrollToList();
      return;
    }
    if (target.hasAttribute("data-filter-band")) {
      var nextBand = target.getAttribute("data-filter-band") || "";
      if (bandSel) bandSel.value = (bandSel.value === nextBand) ? "" : nextBand;
      applyFilter();
      if (bandSel && bandSel.value) scrollToList();
      return;
    }
    if (target.hasAttribute("data-matrix-band")) {
      var mb = target.getAttribute("data-matrix-band") || "";
      var mr = target.getAttribute("data-matrix-rating") || "";
      var already = bandSel && ratingSel && bandSel.value === mb && ratingSel.value === mr;
      if (bandSel) bandSel.value = already ? "" : mb;
      if (ratingSel) ratingSel.value = already ? "" : mr;
      applyFilter();
      if (!already) scrollToList();
      return;
    }
    if (target.hasAttribute("data-open-eid")) {
      openDrawer(target.getAttribute("data-open-eid"));
    }
  });

  var drawer = document.getElementById("hr-detail-drawer");
  var drawerBody = document.getElementById("hr-drawer-body");
  var drawerClose = document.getElementById("hr-drawer-close");

  function closeDrawer() {
    if (!drawer) return;
    if (typeof drawer.close === "function") drawer.close();
    else drawer.removeAttribute("open");
  }

  function openDrawer(eid) {
    var emp = EMP_BY_ID[String(eid)];
    if (!emp || !drawer || !drawerBody) return;
    while (drawerBody.firstChild) drawerBody.removeChild(drawerBody.firstChild);

    var head = mk("div", "drawer-head");
    var left = mk("div");
    var title = mk("h2", "section-title", (emp.masked_name || emp.name || "") + " (" + emp.employee_id + ")");
    var sub = mk("p", "meta-caption",
      emp.division_name + " / " + emp.org_unit_name + " · " + (emp.grade_title || "-") +
      (emp.tenure_years !== null && emp.tenure_years !== undefined ? (" · 근속 " + Number(emp.tenure_years).toFixed(1) + "년") : "") +
      " · " + (emp.employment_type || "-")
    );
    left.appendChild(title);
    left.appendChild(sub);
    var right = mk("div");
    var bCls = emp.band === "High" ? "chip-high" : (emp.band === "Medium" ? "chip-med" : "chip-low");
    right.appendChild(mk("span", "chip " + bCls, emp.band_ko + " (" + emp.band + ")"));
    right.appendChild(document.createTextNode(" "));
    right.appendChild(mk("span", "chip chip-info", emp.prob_bucket || ""));
    head.appendChild(left);
    head.appendChild(right);
    drawerBody.appendChild(head);

    var kv = mk("div", "drawer-kv-grid");
    var kvs = [
      ["최근 평가", emp.recent_rating !== null && emp.recent_rating !== undefined ? Number(emp.recent_rating).toFixed(1) + " / 5" : "–"],
      ["월평균 연장근로(6개월)", emp.overtime_m6 !== null && emp.overtime_m6 !== undefined ? Number(emp.overtime_m6).toFixed(1) + "시간" : "–"],
      ["최근 인상 경과", emp.months_since_raise !== null && emp.months_since_raise !== undefined ? Number(emp.months_since_raise).toFixed(1) + "개월" : "–"],
      ["최근 승진 경과", emp.months_since_promotion !== null && emp.months_since_promotion !== undefined ? Number(emp.months_since_promotion).toFixed(1) + "개월" : "–"],
      ["보상 밴드 위치", fmtPctVal(emp.pay_band_position)],
      ["연차 사용률", fmtPctVal(emp.leave_use_ratio)]
    ];
    for (var k = 0; k < kvs.length; k++) {
      var box = mk("div");
      box.appendChild(mk("div", "drawer-kv-label", kvs[k][0]));
      box.appendChild(mk("div", "drawer-kv-val", kvs[k][1]));
      kv.appendChild(box);
    }
    drawerBody.appendChild(kv);

    var hDrv = mk("h3", "section-title", "주요 지원 요인 및 권장 대화 안내");
    hDrv.style.fontSize = "14px";
    hDrv.style.marginBottom = "8px";
    drawerBody.appendChild(hDrv);

    var drvs = emp.drivers || [];
    if (drvs.length === 0) {
      drawerBody.appendChild(mk("p", "meta-caption", "활성화된 주요 위험 요인이 없어 기본 정기 체크인만 권장됩니다."));
    } else {
      for (var d = 0; d < drvs.length; d++) {
        var drv = drvs[d];
        var dBox = mk("div", "drawer-driver");
        var kindKo = drv.kind === "actionable" ? "개선 가능 요인" : "상황 맥락 요인";
        var dTitle = mk("div");
        dTitle.appendChild(mk("strong", "", drv.driver_title || drv.signal_id));
        dTitle.appendChild(document.createTextNode(" "));
        dTitle.appendChild(mk("span", "chip chip-info", kindKo));
        dBox.appendChild(dTitle);
        dBox.appendChild(mk("p", "", drv.driver_explanation || ""));
        dBox.appendChild(mk("div", "drawer-action", "권장 지원 조치 — " + (drv.action_title || "") + ": " + (drv.action_text || "")));
        drawerBody.appendChild(dBox);
      }
    }

    var tc = emp.team_context || {};
    var tcText = "";
    if (tc.suppressed) {
      tcText = "소속 팀 맥락: 억제됨 (<5명 또는 보완억제)";
    } else {
      var bc = tc.band_counts || {};
      var bs = tc.band_shares || {};
      var fmtB = function(k) {
        return (bc[k] === null || bc[k] === undefined) ? "억제됨" : (bc[k] + "명 (" + (Number(bs[k] || 0) * 100).toFixed(1) + "%)");
      };
      tcText = "소속 팀 맥락 (" + (tc.org_unit_name || "") + ", " + (tc.size || 0) + "명): " +
        "상 " + fmtB("High") + " · 중 " + fmtB("Medium") + " · 하 " + fmtB("Low") +
        (tc.expected_exit_rate !== null && tc.expected_exit_rate !== undefined
          ? (" · 기대 이직률 " + (Number(tc.expected_exit_rate) * 100).toFixed(1) + "%") : "");
    }
    var tcEl = mk("p", "meta-caption", tcText);
    tcEl.style.marginTop = "14px";
    drawerBody.appendChild(tcEl);

    if (typeof drawer.showModal === "function") drawer.showModal();
    else drawer.setAttribute("open", "");
  }

  if (drawerClose) drawerClose.addEventListener("click", closeDrawer);
  if (drawer) {
    drawer.addEventListener("click", function(ev) {
      if (ev.target === drawer) closeDrawer();
    });
  }

  // Formula-neutralized CSV export using masked names only (NFR-6, D34)
  function neutralizeCell(val) {
    var s = val === null || val === undefined ? "" : String(val);
    if (s.length > 0 && "=+-@\t\r".indexOf(s.charAt(0)) !== -1) s = "'" + s;
    return '"' + s.replace(/"/g, '""') + '"';
  }
  var csvBtn = document.getElementById("hr-export-csv");
  var csvStatus = document.getElementById("hr-csv-status");
  if (csvBtn) {
    csvBtn.addEventListener("click", function() {
      var lines = [["순위", "사번", "이름(마스킹)", "본부", "팀", "직급", "근속(년)", "위험구간", "모델추정확률구간", "최근평가", "주요요인", "권장조치"].map(neutralizeCell).join(",")];
      var exported = 0;
      for (var i = 0; i < rows.length; i++) {
        if (rows[i].style.display === "none") continue;
        var emp = EMP_BY_ID[rows[i].getAttribute("data-eid")];
        if (!emp) continue;
        exported++;
        var dTxt = (emp.drivers || []).map(function(d) { return (d.driver_title || "") + ": " + (d.driver_explanation || ""); }).join(" | ");
        var aTxt = (emp.drivers || []).map(function(d) { return d.action_title || ""; }).join(" / ");
        lines.push([
          emp.rank, emp.employee_id, emp.masked_name || emp.name, emp.division_name, emp.org_unit_name,
          emp.grade_title, emp.tenure_years !== null ? emp.tenure_years : "",
          emp.band_ko, emp.prob_bucket, emp.recent_rating !== null ? emp.recent_rating : "", dTxt, aTxt
        ].map(neutralizeCell).join(","));
      }
      var blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = "hr-insight-support-list-" + (DATA.as_of_date || "export") + ".csv";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function() { URL.revokeObjectURL(url); }, 1000);
      if (csvStatus) csvStatus.textContent = "CSV 다운로드 완료 (" + exported.toLocaleString("ko-KR") + "명 · 마스킹 적용)";
    });
  }
})();
""".strip()


def render_hr_dashboard(
    hr_payload: Mapping[str, Any],
    *,
    band_tie_info: Mapping[str, Any] | None = None,
    build_time: str = "",
) -> str:
    """Render self-contained Korean HR-only local operational dashboard HTML (FR-30, FR-37, FR-40, D33, D34)."""
    as_of_str = str(hr_payload.get("as_of_date") or "")
    purpose = str(hr_payload.get("purpose") or "")
    horizon_days = int(hr_payload.get("horizon_days") or 180)
    annual_rate = hr_payload.get("annual_rate")
    rate_pct_str = f"{float(annual_rate) * 100.0:.1f}%" if annual_rate is not None else "-"
    model_version = str(hr_payload.get("model_version") or "scorecard-v1")
    model_family = str(hr_payload.get("model_family") or "-")
    holdout_status = str(hr_payload.get("holdout_status") or "")
    not_validated = bool(hr_payload.get("not_validated_banner"))
    status_badge = "미검증 (--dev)" if not_validated else ("검증 통과" if holdout_status == "passed" else holdout_status)

    employees = list(hr_payload.get("employees") or ())
    n_total = len(employees)
    n_high = sum(1 for e in employees if e.get("band") == "High")
    n_med = sum(1 for e in employees if e.get("band") == "Medium")
    n_hp_high = sum(
        1 for e in employees
        if e.get("band") == "High" and e.get("recent_rating") is not None and float(e["recent_rating"]) >= 4.0
    )

    tie_info = dict(band_tie_info or {})
    ties_high = int(tie_info.get("ties_placed_lower_high") or 0)
    ties_med = int(tie_info.get("ties_placed_lower_medium") or 0)
    top_tie_banner = bool(tie_info.get("top_tie_banner"))

    dev_banner_html = ""
    if not_validated:
        dev_banner_html = (
            '<div class="notice-strip notice-warn">'
            "미검증 (--dev): 홀드아웃 검증 결과가 확인되지 않은 개발 모드 실행입니다."
            "</div>"
        )
    tie_banner_html = ""
    if ties_high or ties_med or top_tie_banner:
        top_msg = (
            " 최상위 동점 그룹이 10%를 초과하여 해당 동점 그룹 전체를 '상'으로 배정했습니다."
            if top_tie_banner
            else ""
        )
        tie_banner_html = (
            '<div class="notice-strip">'
            f"동점자 경계 처리: 상→중 하향 배치 {ties_high:,}명 · 중→하 하향 배치 {ties_med:,}명.{esc(top_msg)}"
            "</div>"
        )

    org_pairs = sorted({(str(e.get("division_name") or ""), str(e.get("org_unit_name") or "")) for e in employees})
    org_options = ['<option value="">전체 조직</option>'] + [
        f'<option value="{esc(d + "||" + t)}">{esc(d)} / {esc(t)}</option>' for d, t in org_pairs
    ]

    filter_bar_html = (
        '<div class="filters" aria-label="전체 업무 패널 공통 필터">'
        f'<label>조직<select id="hr-filter-org">{"".join(org_options)}</select></label>'
        '<label>직원 검색<input id="hr-filter-search" type="search" placeholder="사번·마스킹이름·팀"></label>'
        '<label>위험 구간<select id="hr-filter-band">'
        '<option value="">전체 구간</option>'
        '<option value="High">상 (고위험)</option>'
        '<option value="Medium">중 (중위험)</option>'
        '<option value="Low">하 (저위험)</option>'
        "</select></label>"
        '<label>최근 평가<select id="hr-filter-rating">'
        '<option value="">전체 평가</option>'
        '<option value="4">4점 이상</option>'
        '<option value="3">3~4점 미만</option>'
        '<option value="low">3점 미만</option>'
        '<option value="missing">평가 없음</option>'
        "</select></label>"
        '<button type="button" id="hr-filter-reset">필터 초기화</button>'
        "</div>"
        f'<div class="scope-counter" id="hr-scope-counter" aria-live="polite">선택 {n_total:,}명 / 전체 {n_total:,}명</div>'
    )

    h_pct = (n_high / n_total * 100.0) if n_total else 0.0
    m_pct = (n_med / n_total * 100.0) if n_total else 0.0
    kpi_strip_html = (
        '<div class="kpi-strip" aria-label="선택 범위 요약 지표">'
        f'<div class="kpi-cell"><div class="kpi-label">선택된 구성원</div>'
        f'<div class="kpi-value" id="kpi-selected">{n_total:,}명</div>'
        f'<div class="kpi-sub">향후 {horizon_days}일 · 입력 연간 이직률 {esc(rate_pct_str)}</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">고위험 (상 · 상위 10% 기준)</div>'
        f'<div class="kpi-value kpi-value-high" id="kpi-high">{n_high:,}명 ({h_pct:.1f}%)</div>'
        '<div class="kpi-sub">조기 면담·지원 우선 검토 대상</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">고성과자(4점↑) 중 고위험</div>'
        f'<div class="kpi-value kpi-value-high" id="kpi-hp-high">{n_hp_high:,}명</div>'
        '<div class="kpi-sub">최근 평가 4점 이상 · 상 구간 교차</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">중위험 (중 · 차상위 20% 기준)</div>'
        f'<div class="kpi-value kpi-value-med" id="kpi-med">{n_med:,}명 ({m_pct:.1f}%)</div>'
        '<div class="kpi-sub">정기 체크인·환경 점검 권장</div></div>'
        "</div>"
    )

    header_html = (
        '<header class="topbar">'
        '<div class="topbar-inner">'
        '<div class="title-group">'
        "<h1>HR Insight 개인별 지원 안내 대시보드</h1>"
        f'<p class="title-sub">기준일 {esc(as_of_str)} · 사용 목적: <strong>{esc(purpose)}</strong> · 이름 가운데 글자 마스킹 적용</p>'
        "</div>"
        '<div class="topbar-actions">'
        '<span class="scope-pill scope-pill-hr">HR 담당자 로컬 전용 — 외부 공유 금지</span>'
        f"{theme_toggle_button_html()}"
        "</div>"
        "</div>"
        '<div class="meta-bar"><div class="meta-bar-inner">'
        f'<span>예측 기간 <strong>향후 {horizon_days}일</strong></span>'
        f'<span>입력 연간 이직률 <strong>{esc(rate_pct_str)}</strong></span>'
        f'<span>모델 <strong>{esc(model_version)} ({esc(model_family)})</strong></span>'
        f'<span>검증 상태 <strong>{esc(status_badge)}</strong></span>'
        f'<span>대상 인원 <strong>{n_total:,}명</strong></span>'
        f'<span>생성 시각 <strong>{esc(build_time or "-")}</strong></span>'
        "</div></div>"
        "</header>"
    )

    drawer_html = (
        '<dialog id="hr-detail-drawer" class="detail-drawer" aria-label="구성원 상세 지원 안내">'
        '<div style="display:flex;justify-content:flex-end;margin-bottom:4px">'
        '<button type="button" id="hr-drawer-close" class="btn-quiet">닫기</button>'
        "</div>"
        '<div id="hr-drawer-body"></div>'
        "</dialog>"
    )

    body_html = (
        f"{header_html}\n"
        '<main class="container">\n'
        f'<div class="notice-strip">{esc(USAGE_LIMIT_KO)}</div>\n'
        f"{dev_banner_html}\n"
        f"{tie_banner_html}\n"
        f"{filter_bar_html}\n"
        f"{kpi_strip_html}\n"
        f"{_render_team_overview_section(employees)}\n"
        f"{_render_matrix_and_dist_section(employees)}\n"
        f"{_render_employee_table_section(employees)}\n"
        f"{_render_operational_sections(hr_payload.get('operational_metrics'))}\n"
        f"{_render_fairness_disclosure(hr_payload.get('fairness_audit'))}\n"
        f"{drawer_html}\n"
        '<footer class="footer-note">'
        "<span>HR Insight · HR 담당자 로컬 전용 · 이름 마스킹 적용 · 외부 공유 금지</span>"
        f"<span>기준일 {esc(as_of_str)} · 원본 실명 미포함</span>"
        "</footer>\n"
        "</main>"
    )

    return render_html_document(
        title=f"HR Insight HR-Only 지원 대시보드 ({as_of_str})",
        body_html=body_html,
        embedded_data=hr_payload,
        inline_js=_HR_INLINE_JS,
    )
