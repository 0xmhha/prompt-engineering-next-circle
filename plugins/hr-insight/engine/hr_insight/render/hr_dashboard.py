"""Self-contained Korean HR-only local dashboard renderer (FR-30, FR-37, FR-40, FR-47..49)."""

from __future__ import annotations

import copy
import datetime
from typing import Any, Mapping

from hr_insight.render.html_common import (
    SUPPRESSED_LABEL_KO,
    USAGE_LIMIT_KO,
    esc,
    format_count_with_share,
    format_pct,
    render_html_document,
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
        parts = []
        for k, v in val.items():
            if v is not None:
                parts.append(f"{k}={_format_actual_value(v)}")
        return ", ".join(parts) if parts else "해당 없음"
    return str(val)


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
    """Assemble deterministic canonical HR-only payload (FR-30, FR-37, Acceptance 4)."""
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

    sorted_recs = sorted(
        score_result.employee_records,
        key=lambda r: (
            _BAND_ORDER.get(str(r.get("band")), 9),
            -float(r.get("score") or 0.0),
            str(r.get("employee_id") or ""),
        ),
    )

    employees_out: list[dict[str, Any]] = []
    for rec in sorted_recs:
        eid = str(rec.get("employee_id") or "")
        name = str(rec.get("name") or "")
        div = str(rec.get("division_name") or "")
        team = str(rec.get("org_unit_name") or "")
        band = str(rec.get("band") or "Low")
        prob_bucket = str(rec.get("prob_bucket") or "")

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
        employees_out.append(
            {
                "employee_id": eid,
                "name": name,
                "division_name": div,
                "org_unit_name": team,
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
        "employees": employees_out,
    }


def _render_fairness_section(fairness_audit: Mapping[str, Any] | None) -> str:
    attrs = (fairness_audit or {}).get("attributes") or {}
    blocks: list[str] = []
    for attr_key, attr_ko in _FAIRNESS_ATTR_ORDER:
        info = attrs.get(attr_key)
        if not isinstance(info, Mapping):
            blocks.append(
                f'<div class="kpi-card" style="margin-bottom:10px">'
                f'<div class="kpi-label">{esc(attr_ko)}</div>'
                '<div class="kpi-sub">데이터 없음</div></div>'
            )
            continue

        if info.get("suppressed"):
            blocks.append(
                f'<div class="kpi-card" style="margin-bottom:10px">'
                f'<div class="kpi-label">{esc(attr_ko)}</div>'
                f'<div><span class="chip chip-sup">억제됨 (5명 미만 집단 포함)</span></div>'
                "</div>"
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
            rows_html.append(
                f"<tr><td>{esc(gname)}{ref_badge}</td>"
                f'<td class="num">{int(g.get("n") or 0):,}명</td>'
                f'<td class="num">{int(g.get("high_count") or 0):,}명</td>'
                f'<td class="num">{rate * 100.0:.1f}% ({r_lo * 100.0:.1f}–{r_hi * 100.0:.1f}%)</td>'
                f'<td class="num">{esc(ratio_str)}</td>'
                f"<td>{esc(direction_ko)}</td></tr>"
            )
        blocks.append(
            f'<div style="margin-bottom:14px">'
            f'<h3 style="margin:8px 0 6px;font-size:13.5px;color:#334155">{esc(attr_ko)}</h3>'
            '<div class="table-wrap"><table><thead><tr>'
            "<th>집단</th><th class='num'>인원</th><th class='num'>상(고위험) 인원</th>"
            "<th class='num'>고위험 비율 (95% 신뢰구간)</th><th class='num'>비율비 (95% 신뢰구간)</th>"
            "<th>방향성 해석</th>"
            "</tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table></div></div>"
        )

    return (
        '<section class="section-card" id="fairness-audit">'
        '<h2 class="section-title">보호속성 공정성 점검 (FR-13 · FR-40)</h2>'
        '<p class="section-desc">보호속성은 위험 점수 산출에 전혀 사용되지 않으며(FR-13), 사후 공정성 점검 전용으로만 활용됩니다. '
        "어느 한 하위 집단이라도 5명 미만이면 해당 속성 전체가 억제됩니다.</p>"
        f"{''.join(blocks)}"
        "</section>"
    )


def _render_employee_cards(employees: list[Mapping[str, Any]]) -> str:
    divisions = sorted({str(e.get("division_name") or "") for e in employees if e.get("division_name")})
    div_options = ['<option value="">전체 본부</option>'] + [
        f'<option value="{esc(d)}">{esc(d)}</option>' for d in divisions
    ]

    cards: list[str] = []
    for emp in employees:
        eid = str(emp.get("employee_id") or "")
        name = str(emp.get("name") or "")
        div = str(emp.get("division_name") or "")
        team = str(emp.get("org_unit_name") or "")
        band = str(emp.get("band") or "Low")
        band_ko = str(emp.get("band_ko") or _BAND_KO.get(band, band))
        chip_cls = _BAND_CHIP_CLS.get(band, "chip-low")
        prob_bucket = str(emp.get("prob_bucket") or "")

        drv_boxes: list[str] = []
        for drv in emp.get("drivers") or ():
            kind_ko = "개선 가능 요인" if drv.get("kind") == "actionable" else "상황 맥락 요인"
            drv_boxes.append(
                '<div class="driver-box">'
                f'<div><strong>{esc(drv.get("driver_title"))}</strong> '
                f'<span class="chip chip-info">{esc(drv.get("signal_id"))} · {esc(kind_ko)}</span></div>'
                f'<div style="margin-top:4px;font-size:12.5px">{esc(drv.get("driver_explanation"))}</div>'
                f'<div class="action-box"><strong>권장 지원 조치 — {esc(drv.get("action_title"))}:</strong> '
                f'{esc(drv.get("action_text"))}</div>'
                "</div>"
            )
        if not drv_boxes:
            drv_boxes.append(
                '<div class="driver-box">활성화된 주요 위험 요인이 없어 기본 정기 체크인만 권장됩니다.</div>'
            )

        tctx = emp.get("team_context") or {}
        if tctx.get("suppressed"):
            tctx_html = f'<span class="chip chip-sup">소속 팀 맥락: {esc(SUPPRESSED_LABEL_KO)}</span>'
        else:
            tsize = int(tctx.get("size") or 0)
            bc = tctx.get("band_counts") or {}
            bs = tctx.get("band_shares") or {}
            tctx_html = (
                f"소속 팀 맥락 ({esc(team)}, {tsize:,}명): "
                f"상 {esc(format_count_with_share(bc.get('High'), bs.get('High')))} · "
                f"중 {esc(format_count_with_share(bc.get('Medium'), bs.get('Medium')))} · "
                f"하 {esc(format_count_with_share(bc.get('Low'), bs.get('Low')))}"
            )

        cards.append(
            f'<article class="person-card" data-band="{esc(band)}" data-division="{esc(div)}" '
            f'data-search="{esc((eid + " " + name + " " + div + " " + team).casefold())}">'
            '<div class="person-header">'
            "<div>"
            f'<strong style="font-size:15px">{esc(name)}</strong> '
            f'<span style="color:#475569;font-size:12.5px">({esc(eid)})</span> · '
            f'<span style="font-size:13px">{esc(div)} / {esc(team)}</span>'
            "</div>"
            "<div>"
            f'<span class="chip {chip_cls}">{esc(band_ko)} ({esc(band)})</span> '
            f'<span class="chip chip-info">{esc(prob_bucket)} · 입력 이직률 기반 모델 추정 구간</span>'
            "</div>"
            "</div>"
            f'<div class="driver-list">{"".join(drv_boxes)}</div>'
            f'<div style="margin-top:10px;font-size:12px;color:#475569">{tctx_html}</div>'
            "</article>"
        )

    return (
        '<section class="section-card" id="individual-support-list">'
        '<h2 class="section-title">구성원별 지원 요인 및 권장 대화 안내 (FR-30 · FR-37)</h2>'
        '<p class="section-desc">고정 문구 테이블(phrases.ko.json)로 코드에서 직접 조립된 안내입니다. '
        "표시된 확률 구간은 입력 연간 이직률 기반 모델 추정 구간(5%p 반올림 구간)이며 통계적 신뢰구간이 아닙니다.</p>"
        '<div class="filter-bar">'
        '<select id="hr-filter-band" aria-label="위험 구간 필터">'
        '<option value="">전체 구간</option>'
        '<option value="High">상 (High)</option>'
        '<option value="Medium">중 (Medium)</option>'
        '<option value="Low">하 (Low)</option>'
        "</select>"
        f'<select id="hr-filter-div" aria-label="본부 필터">{"".join(div_options)}</select>'
        '<input id="hr-filter-search" type="search" placeholder="사번·이름·팀 검색">'
        "</div>"
        f'<div id="hr-cards-wrap">{"".join(cards)}</div>'
        "</section>"
    )


_HR_INLINE_JS: str = """
(function() {
  var bandSel = document.getElementById("hr-filter-band");
  var divSel = document.getElementById("hr-filter-div");
  var searchInp = document.getElementById("hr-filter-search");
  var cards = document.querySelectorAll(".person-card");

  function applyFilter() {
    var b = bandSel ? bandSel.value : "";
    var d = divSel ? divSel.value : "";
    var q = searchInp ? String(searchInp.value || "").trim().toLowerCase() : "";
    for (var i = 0; i < cards.length; i++) {
      var card = cards[i];
      var matchBand = !b || card.getAttribute("data-band") === b;
      var matchDiv = !d || card.getAttribute("data-division") === d;
      var hay = String(card.getAttribute("data-search") || "");
      var matchQ = !q || hay.indexOf(q) !== -1;
      card.style.display = (matchBand && matchDiv && matchQ) ? "" : "none";
    }
  }

  if (bandSel) bandSel.addEventListener("change", applyFilter);
  if (divSel) divSel.addEventListener("change", applyFilter);
  if (searchInp) searchInp.addEventListener("input", applyFilter);
})();
""".strip()


def render_hr_dashboard(
    hr_payload: Mapping[str, Any],
    *,
    band_tie_info: Mapping[str, Any] | None = None,
    build_time: str = "",
) -> str:
    """Render self-contained Korean HR-only local dashboard HTML (FR-30, FR-37, FR-40)."""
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

    tie_info = dict(band_tie_info or {})
    ties_high = int(tie_info.get("ties_placed_lower_high") or 0)
    ties_med = int(tie_info.get("ties_placed_lower_medium") or 0)
    top_tie_banner = bool(tie_info.get("top_tie_banner"))

    dev_banner_html = ""
    if not_validated:
        dev_banner_html = (
            '<div class="banner banner-warn">'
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
            '<div class="banner banner-limit">'
            f"동점자 경계 처리(D30): 상→중 하향 배치 {ties_high:,}명 · 중→하 하향 배치 {ties_med:,}명.{esc(top_msg)}"
            "</div>"
        )

    header_html = (
        '<header class="header-card">'
        '<div class="header-top">'
        "<div>"
        '<h1 class="header-title">HR Insight 개인별 지원 안내 대시보드</h1>'
        f'<p class="header-subtitle">사용 목적(FR-49): <strong>{esc(purpose)}</strong></p>'
        "</div>"
        '<span class="scope-pill">HR 담당자 로컬 전용 — 외부 공유 금지</span>'
        "</div>"
        '<div class="meta-strip">'
        f'<span class="meta-item">기준일: <strong>{esc(as_of_str)}</strong></span>'
        f'<span class="meta-item">생성 시각: <strong>{esc(build_time or "-")}</strong></span>'
        f'<span class="meta-item">예측 기간: <strong>향후 {horizon_days}일</strong></span>'
        f'<span class="meta-item">입력 연간 이직률: <strong>{esc(rate_pct_str)}</strong></span>'
        f'<span class="meta-item">모델: <strong>{esc(model_version)} ({esc(model_family)})</strong></span>'
        f'<span class="meta-item">검증 상태: <strong>{esc(status_badge)}</strong></span>'
        f'<span class="meta-item">대상 인원: <strong>{int(hr_payload.get("scored_count") or 0):,}명</strong></span>'
        "</div>"
        "</header>"
        f'<div class="banner banner-limit">{esc(USAGE_LIMIT_KO)}</div>'
        f"{dev_banner_html}"
        f"{tie_banner_html}"
    )

    fairness_html = _render_fairness_section(hr_payload.get("fairness_audit"))
    cards_html = _render_employee_cards(list(hr_payload.get("employees") or ()))

    body_html = (
        '<main class="container">\n'
        f"{header_html}\n"
        f"{fairness_html}\n"
        f"{cards_html}\n"
        '<footer class="footer-note">HR Insight v1 · HR 담당자 로컬 전용 파일 · 외부 전송 및 공유 금지</footer>\n'
        "</main>"
    )

    return render_html_document(
        title=f"HR Insight HR-Only 지원 대시보드 ({as_of_str})",
        body_html=body_html,
        embedded_data=hr_payload,
        inline_js=_HR_INLINE_JS,
    )
