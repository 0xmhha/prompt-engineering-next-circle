"""Self-contained Korean model-free fallback organization dashboard renderer (FR-38, FR-39, D21)."""

from __future__ import annotations

import copy
from typing import Any, Mapping

from hr_insight.render.html_common import (
    NARRATIVE_END_MARKER,
    NARRATIVE_START_MARKER,
    SUPPRESSED_LABEL_KO,
    USAGE_LIMIT_KO,
    esc,
    format_narrative_paragraphs,
    render_html_document,
    theme_toggle_button_html,
)

_FALLBACK_METRIC_TABS: tuple[tuple[str, str], ...] = (
    ("overtime_change_pct", "초과근무 변화율 (%)"),
    ("leave_use_ratio", "법정 연차 대비 사용률"),
    ("pay_band_position", "급여 밴드 내 위치"),
)


def _fmt_ratio_or_pct(metric_key: str, val: float | None) -> str:
    if val is None:
        return "-"
    fval = float(val)
    if metric_key == "overtime_change_pct":
        return f"{fval:+.1f}%"
    return f"{fval * 100.0:.1f}%"


def _render_metric_table(
    metric_key: str,
    metric_block: Mapping[str, Any],
) -> str:
    org_row = metric_block.get("org") or {}
    org_str = (
        SUPPRESSED_LABEL_KO
        if org_row.get("suppressed")
        else f"{int(org_row.get('count') or 0):,}명 · 평균 {_fmt_ratio_or_pct(metric_key, org_row.get('mean'))} · 중앙값 {_fmt_ratio_or_pct(metric_key, org_row.get('median'))}"
    )

    sections: list[str] = [
        f'<p class="section-desc">전체 조직 요약: <strong>{esc(org_str)}</strong></p>'
    ]
    for dim_key, dim_label in (
        ("division", "본부별"),
        ("org_unit", "팀별"),
        ("job_family", "직군별"),
        ("grade", "직급별"),
        ("tenure_band", "근속구간별"),
    ):
        rows_html: list[str] = []
        for item in metric_block.get(dim_key) or ():
            label = (
                f"{item.get('division_name', '')} / {item.get('org_unit_name', item.get('key', ''))}"
                if dim_key == "org_unit"
                else str(item.get("key") or "")
            )
            if item.get("suppressed"):
                rows_html.append(
                    f"<tr><td>{esc(label)}</td>"
                    f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                    '<td class="num">-</td><td class="num">-</td></tr>'
                )
            else:
                rows_html.append(
                    f"<tr><td>{esc(label)}</td>"
                    f'<td class="num">{int(item.get("count") or 0):,}명</td>'
                    f'<td class="num">{esc(_fmt_ratio_or_pct(metric_key, item.get("mean")))}</td>'
                    f'<td class="num">{esc(_fmt_ratio_or_pct(metric_key, item.get("median")))}</td></tr>'
                )
        sections.append(
            f'<h3 style="margin:14px 0 6px;font-size:13.5px;color:#334155">{esc(dim_label)}</h3>'
            '<div class="table-wrap"><table><thead><tr>'
            "<th>구분</th><th class='num'>집계 인원</th><th class='num'>평균</th><th class='num'>중앙값</th>"
            "</tr></thead><tbody>"
            + "".join(rows_html)
            + "</tbody></table></div>"
        )
    return "".join(sections)


def _render_pay_band_distribution(dist_items: list[Mapping[str, Any]]) -> str:
    rows: list[str] = []
    for item in dist_items:
        bucket = str(item.get("bucket") or "")
        if item.get("suppressed"):
            rows.append(
                f"<tr><td>{esc(bucket)}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td><td>-</td></tr>'
            )
        else:
            cnt = int(item.get("count") or 0)
            share = float(item.get("share") or 0.0)
            rows.append(
                f"<tr><td>{esc(bucket)}</td>"
                f'<td class="num">{cnt:,}명</td>'
                f'<td class="num">{share * 100.0:.1f}%</td>'
                f'<td><div class="theme-bar-track"><div class="theme-bar-fill" style="width:{min(100.0, share * 100.0):.1f}%"></div></div></td></tr>'
            )
    return (
        '<section class="section-card">'
        '<h2 class="section-title">급여 밴드 구간 분포 (모델 미사용)</h2>'
        '<p class="section-desc">급여 밴드 내 상대 위치(0=하한, 1=상한) 분포이며 5명 미만 구간은 억제됩니다.</p>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>밴드 위치 구간</th><th class='num'>인원</th><th class='num'>비중</th><th>분포</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></section>"
    )


def _render_survey_means_section(survey_means: Mapping[str, Any]) -> str:
    if not survey_means.get("available"):
        return (
            '<section class="section-card">'
            '<h2 class="section-title">팀·본부별 설문 표준화 평균 (모델 미사용)</h2>'
            '<div class="banner banner-fallback">기준일 이전 마감된 설문 데이터가 없습니다.</div>'
            "</section>"
        )

    org_sv = survey_means.get("org") or {}
    org_txt = (
        SUPPRESSED_LABEL_KO
        if org_sv.get("suppressed")
        else f"{int(org_sv.get('n_respondents') or 0):,}명 응답 · 평균 z = {float(org_sv.get('mean_z') or 0.0):+.2f}"
    )

    rows_div: list[str] = []
    for item in survey_means.get("division") or ():
        if item.get("suppressed"):
            rows_div.append(
                f"<tr><td>{esc(item.get('key'))}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td></tr>'
            )
        else:
            rows_div.append(
                f"<tr><td>{esc(item.get('key'))}</td>"
                f'<td class="num">{int(item.get("n_respondents") or 0):,}명</td>'
                f'<td class="num">{float(item.get("mean_z") or 0.0):+.2f}</td></tr>'
            )

    rows_team: list[str] = []
    for item in survey_means.get("org_unit") or ():
        if item.get("suppressed"):
            rows_team.append(
                f"<tr><td>{esc(item.get('division_name'))}</td><td>{esc(item.get('org_unit_name') or item.get('key'))}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td></tr>'
            )
        else:
            rows_team.append(
                f"<tr><td>{esc(item.get('division_name'))}</td><td>{esc(item.get('org_unit_name') or item.get('key'))}</td>"
                f'<td class="num">{int(item.get("n_respondents") or 0):,}명</td>'
                f'<td class="num">{float(item.get("mean_z") or 0.0):+.2f}</td></tr>'
            )

    return (
        '<section class="section-card">'
        '<h2 class="section-title">팀·본부별 설문 표준화 평균 (모델 미사용)</h2>'
        f'<p class="section-desc">최근 마감 설문({esc(survey_means.get("latest_closed_at"))}) 기준 문항별 z-점수 평균 · '
        f'조직 전체: <strong>{esc(org_txt)}</strong></p>'
        '<h3 style="margin:10px 0 6px;font-size:13.5px;color:#334155">본부별 설문 평균</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>본부</th><th class='num'>응답 인원</th><th class='num'>표준화 평균 (z)</th>"
        "</tr></thead><tbody>"
        + "".join(rows_div)
        + "</tbody></table></div>"
        '<h3 style="margin:14px 0 6px;font-size:13.5px;color:#334155">팀별 설문 평균</h3>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>본부</th><th>팀</th><th class='num'>응답 인원</th><th class='num'>표준화 평균 (z)</th>"
        "</tr></thead><tbody>"
        + "".join(rows_team)
        + "</tbody></table></div></section>"
    )


def _render_headcount_slices_section(slices_1d: Mapping[str, Any]) -> str:
    rows_div: list[str] = []
    for item in slices_1d.get("division") or ():
        if item.get("suppressed"):
            rows_div.append(
                f"<tr><td>{esc(item.get('key'))}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td></tr>'
            )
        else:
            rows_div.append(
                f"<tr><td>{esc(item.get('key'))}</td>"
                f'<td class="num">{int(item.get("count") or 0):,}명</td></tr>'
            )
    return (
        '<section class="section-card" id="fallback-headcount-slices">'
        '<h2 class="section-title">조직 인원 구성 현황 (위험 점수·구간 미포함)</h2>'
        '<p class="section-desc">5명 미만 또는 보완억제 대상 조직은 숨김 처리되며, 어떠한 위험 예측 수치도 포함되지 않습니다.</p>'
        '<div class="tabs">'
        '<button type="button" class="tab-btn active" data-fb-slice="division">본부</button>'
        '<button type="button" class="tab-btn" data-fb-slice="org_unit">팀</button>'
        '<button type="button" class="tab-btn" data-fb-slice="job_family">직군</button>'
        '<button type="button" class="tab-btn" data-fb-slice="grade">직급</button>'
        '<button type="button" class="tab-btn" data-fb-slice="tenure_band">근속구간</button>'
        '<button type="button" class="tab-btn" data-fb-slice="division_x_job_family">본부 × 직군</button>'
        '<button type="button" class="tab-btn" data-fb-slice="division_x_grade">본부 × 직급</button>'
        '<button type="button" class="tab-btn" data-fb-slice="division_x_tenure_band">본부 × 근속구간</button>'
        "</div>"
        '<div class="table-wrap" id="fb-slice-display">'
        "<table><thead><tr><th>구분</th><th class='num'>재직 인원</th></tr></thead><tbody>"
        + "".join(rows_div)
        + "</tbody></table></div></section>"
    )


_FALLBACK_INLINE_JS: str = r"""
(function() {
  var dataEl = document.getElementById("hr-insight-data");
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || "{}");
  var SUP_TEXT = "억제됨 (<5명 또는 보완억제)";

  function makeEl(tag, cls, txt) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (txt !== undefined && txt !== null) el.textContent = String(txt);
    return el;
  }

  function renderFbSlice(sliceKey) {
    var container = document.getElementById("fb-slice-display");
    if (!container) return;
    while (container.firstChild) container.removeChild(container.firstChild);

    var s1d = DATA.slices_1d || {};
    var s2d = DATA.slices_2d_division || {};
    var table = document.createElement("table");
    var thead = document.createElement("thead");
    var tbody = document.createElement("tbody");

    if (s1d[sliceKey]) {
      var hr = document.createElement("tr");
      if (sliceKey === "org_unit") {
        hr.appendChild(makeEl("th", "", "본부"));
        hr.appendChild(makeEl("th", "", "팀"));
      } else {
        hr.appendChild(makeEl("th", "", "구분"));
      }
      hr.appendChild(makeEl("th", "num", "재직 인원"));
      thead.appendChild(hr);

      var rows = s1d[sliceKey];
      for (var i = 0; i < rows.length; i++) {
        var item = rows[i];
        var tr = document.createElement("tr");
        if (sliceKey === "org_unit") {
          tr.appendChild(makeEl("td", "", item.division_name || ""));
          tr.appendChild(makeEl("td", "", item.org_unit_name || item.key || ""));
        } else {
          tr.appendChild(makeEl("td", "", item.key || ""));
        }
        var td = makeEl("td", "num");
        if (item.suppressed) {
          td.appendChild(makeEl("span", "chip chip-sup", SUP_TEXT));
        } else {
          td.textContent = Number(item.count || 0).toLocaleString("ko-KR") + "명";
        }
        tr.appendChild(td);
        tbody.appendChild(tr);
      }
    } else if (s2d[sliceKey]) {
      var tbl = s2d[sliceKey];
      var cols = tbl.cols || [];
      var rowNames = tbl.rows || [];
      var byRc = {};
      var cells = tbl.cells || [];
      for (var c = 0; c < cells.length; c++) {
        byRc[cells[c].row + "||" + cells[c].col] = cells[c];
      }
      var hr2 = document.createElement("tr");
      hr2.appendChild(makeEl("th", "", "본부 \\ 구분"));
      for (var ci = 0; ci < cols.length; ci++) {
        hr2.appendChild(makeEl("th", "num", cols[ci]));
      }
      thead.appendChild(hr2);
      for (var ri = 0; ri < rowNames.length; ri++) {
        var rname = rowNames[ri];
        var tr2 = document.createElement("tr");
        tr2.appendChild(makeEl("td", "", rname));
        for (var cj = 0; cj < cols.length; cj++) {
          var cell = byRc[rname + "||" + cols[cj]];
          var td2 = makeEl("td", "num");
          if (!cell || cell.suppressed) {
            td2.appendChild(makeEl("span", "chip chip-sup", SUP_TEXT));
          } else {
            td2.textContent = Number(cell.count || 0).toLocaleString("ko-KR") + "명";
          }
          tr2.appendChild(td2);
        }
        tbody.appendChild(tr2);
      }
    }
    table.appendChild(thead);
    table.appendChild(tbody);
    container.appendChild(table);
  }

  var btns = document.querySelectorAll("[data-fb-slice]");
  for (var b = 0; b < btns.length; b++) {
    btns[b].addEventListener("click", function(ev) {
      var target = ev.currentTarget;
      for (var k = 0; k < btns.length; k++) btns[k].classList.remove("active");
      target.classList.add("active");
      renderFbSlice(target.getAttribute("data-fb-slice"));
    });
  }
})();
""".strip()


def render_fallback_dashboard(
    safe_summary: Mapping[str, Any],
    *,
    build_time: str = "",
    narrative_text: str | None = None,
) -> str:
    """Render self-contained model-free fallback organization dashboard HTML (FR-38, FR-39)."""
    as_of_str = str(safe_summary.get("as_of_date") or "")
    horizon_days = int(safe_summary.get("horizon_days") or 180)
    model_version = str(safe_summary.get("model_version") or "scorecard-v1")

    key_counts_in = safe_summary.get("key_counts") or {}
    active_cnt = key_counts_in.get("active_employees")
    on_leave_cnt = int(key_counts_in.get("on_leave") or 0)
    contract_ends = copy.deepcopy(key_counts_in.get("contract_ends") or {})

    # Strip any risk fields if ever accidentally present
    clean_key_counts = {
        "scored": 0,
        "active_employees": active_cnt,
        "on_leave": on_leave_cnt,
        "contract_ends": contract_ends,
    }

    suppressed_slices = safe_summary.get("suppressed_slices") or {}
    slices_1d = copy.deepcopy(suppressed_slices.get("slices_1d") or {})
    slices_2d_div = copy.deepcopy(suppressed_slices.get("slices_2d_division") or {})
    for items in slices_1d.values():
        for entry in items:
            for forbidden in ("band_counts", "band_shares", "expected_exits", "expected_exit_rate"):
                entry.pop(forbidden, None)
    for tbl in slices_2d_div.values():
        for cell in tbl.get("cells") or ():
            for forbidden in ("band_counts", "band_shares", "expected_exits", "expected_exit_rate"):
                cell.pop(forbidden, None)

    fallback_metrics = copy.deepcopy(safe_summary.get("fallback_metrics") or {})

    active_display = SUPPRESSED_LABEL_KO if active_cnt is None else f"{int(active_cnt):,}명"
    if contract_ends.get("suppressed"):
        ce_display = SUPPRESSED_LABEL_KO
    else:
        ce_display = f"{int(contract_ends.get('count') or 0):,}명"

    header_html = (
        '<header class="topbar">'
        '<div class="topbar-inner">'
        '<div class="title-group">'
        "<h1>모델 미사용 — 대체 조직 뷰 (HR 부서 내부 전용)</h1>"
        '<p class="title-sub">검증 게이트 미충족에 따른 모델 미사용 모드 · 위험 점수 및 예측 수치 없음</p>'
        "</div>"
        '<div class="topbar-actions">'
        '<span class="scope-pill">HR 부서 내부 전용</span>'
        f"{theme_toggle_button_html()}"
        "</div>"
        "</div>"
        '<div class="meta-bar"><div class="meta-bar-inner">'
        f'<span>기준일 <strong>{esc(as_of_str)}</strong></span>'
        f'<span>생성 시각 <strong>{esc(build_time or "-")}</strong></span>'
        f'<span>계약만료 집계 창 <strong>향후 {horizon_days}일</strong></span>'
        f'<span>참조 모델 버전 <strong>{esc(model_version)}</strong></span>'
        '<span>운용 모드 <strong>모델 미사용 (대체 조직 뷰)</strong></span>'
        "</div></div>"
        "</header>"
    )

    kpi_html = (
        '<div class="kpi-strip">'
        f'<div class="kpi-cell"><div class="kpi-label">재직 집계 대상 인원</div><div class="kpi-value">{esc(active_display)}</div><div class="kpi-sub">모델 미사용 기본 모수</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">휴직 제외 인원</div><div class="kpi-value">{on_leave_cnt:,}명</div><div class="kpi-sub">집계 모수 제외</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">계약만료 예정 (별도 항목)</div><div class="kpi-value">{esc(ce_display)}</div><div class="kpi-sub">향후 {horizon_days}일 내</div></div>'
        '<div class="kpi-cell"><div class="kpi-label">운용 상태</div><div class="kpi-value">모델 미사용</div><div class="kpi-sub">기본 조직 지표만 표시</div></div>'
        "</div>"
    )

    metric_sections: list[str] = []
    for mkey, mtitle in _FALLBACK_METRIC_TABS:
        mblock = fallback_metrics.get(mkey)
        if isinstance(mblock, Mapping):
            metric_sections.append(
                '<section class="section-card">'
                f'<h2 class="section-title">{esc(mtitle)} (모델 미사용)</h2>'
                f"{_render_metric_table(mkey, mblock)}"
                "</section>"
            )

    pb_dist_html = _render_pay_band_distribution(
        list(fallback_metrics.get("pay_band_position_distribution") or ())
    )
    sv_html = _render_survey_means_section(fallback_metrics.get("survey_means") or {})
    slices_html = _render_headcount_slices_section(slices_1d)

    if narrative_text is not None:
        nar_inner = (
            f"{NARRATIVE_START_MARKER}\n"
            f'<div id="org-narrative-content" class="narrative-box">\n'
            f"{format_narrative_paragraphs(narrative_text)}\n"
            f"</div>\n"
            f"{NARRATIVE_END_MARKER}"
        )
    else:
        nar_inner = (
            f"{NARRATIVE_START_MARKER}\n"
            '<div id="org-narrative-content" class="narrative-box">'
            "<p>조직 요약 서술문이 아직 삽입되지 않았습니다. <code>render-org</code> 단계에서 안전 검증 후 반영됩니다.</p>"
            "</div>\n"
            f"{NARRATIVE_END_MARKER}"
        )

    narrative_section_html = (
        '<section class="section-card" id="org-narrative">'
        '<h2 class="section-title">조직 현황 요약 서술 (Safe Summary 기반)</h2>'
        '<p class="section-desc">모델 미사용 대체 뷰 기준 수치 일치 검증(FR-43)을 통과한 서술문만 반영됩니다.</p>'
        f"{nar_inner}"
        "</section>"
    )

    body_html = (
        f"{header_html}\n"
        '<main class="container">\n'
        f'<div class="notice-strip">{esc(USAGE_LIMIT_KO)}</div>\n'
        '<div class="notice-strip notice-warn">'
        "안내: 모델이 검증 기준을 통과하지 못하여 개인 위험 점수·위험 구간·기대 이탈 인원·대체비용은 생성되지 않으며, "
        "모델 없이 산출 가능한 조직 현황 지표(초과근무 변화율, 연차 사용률, 급여 밴드 위치, 설문 평균)만 표시됩니다."
        "</div>\n"
        f"{kpi_html}\n"
        f"{''.join(metric_sections)}\n"
        f"{pb_dist_html}\n"
        f"{sv_html}\n"
        f"{slices_html}\n"
        f"{narrative_section_html}\n"
        '<footer class="footer-note"><span>HR Insight · 모델 미사용 대체 조직 뷰 · 외부 네트워크 통신 차단</span></footer>\n'
        "</main>"
    )

    embedded_data: dict[str, Any] = {
        "mode": "fallback",
        "suppression_enabled": bool(safe_summary.get("suppression_enabled", False)),
        "as_of_date": as_of_str,
        "horizon_days": horizon_days,
        "model_version": model_version,
        "holdout_status": str(safe_summary.get("holdout_status") or "failed"),
        "key_counts": clean_key_counts,
        "slices_1d": slices_1d,
        "slices_2d_division": slices_2d_div,
        "fallback_metrics": fallback_metrics,
    }

    return render_html_document(
        title=f"HR Insight 대체 조직 뷰 ({as_of_str})",
        body_html=body_html,
        embedded_data=embedded_data,
        inline_js=_FALLBACK_INLINE_JS,
    )
