"""Self-contained Korean organization risk dashboard renderer (FR-32..FR-36a, D25, D30, D32)."""

from __future__ import annotations

import copy
import re
from typing import Any, Mapping

from hr_insight.render.html_common import (
    NARRATIVE_END_MARKER,
    NARRATIVE_START_MARKER,
    SUPPRESSED_LABEL_KO,
    USAGE_LIMIT_KO,
    esc,
    format_count_with_share,
    format_krw_million,
    format_narrative_paragraphs,
    format_pct,
    render_html_document,
)

_NARRATIVE_SLOT_RE = re.compile(
    re.escape(NARRATIVE_START_MARKER) + r".*?" + re.escape(NARRATIVE_END_MARKER),
    re.DOTALL,
)

_1D_TABS: tuple[tuple[str, str], ...] = (
    ("division", "본부"),
    ("org_unit", "팀"),
    ("job_family", "직군"),
    ("grade", "직급"),
    ("tenure_band", "근속구간"),
)

_2D_TABS: tuple[tuple[str, str], ...] = (
    ("division_x_job_family", "본부 × 직군"),
    ("division_x_grade", "본부 × 직급"),
    ("division_x_tenure_band", "본부 × 근속구간"),
)

_SCENARIO_KO_LABELS: dict[int, str] = {
    20: "20% (CAP 2012: 중앙값 21%, 연봉 5만 달러 미만 20%)",
    33: "33% (Work Institute 33%)",
    100: "100% (Gallup 0.5–2배 · 0.5–2 times salary)",
}


def render_org_with_narrative(html_text: str, narrative_text: str) -> str:
    """Replace the narrative slot in an organization HTML file with HTML-escaped paragraphs."""
    if not _NARRATIVE_SLOT_RE.search(html_text):
        raise ValueError("Organization HTML does not contain narrative slot markers.")
    inner_html = (
        f"{NARRATIVE_START_MARKER}\n"
        f'<div id="org-narrative-content" class="narrative-box">\n'
        f"{format_narrative_paragraphs(narrative_text)}\n"
        f"</div>\n"
        f"{NARRATIVE_END_MARKER}"
    )
    return _NARRATIVE_SLOT_RE.sub(lambda _m: inner_html, html_text, count=1)


def _stacked_bar_html(entry: Mapping[str, Any]) -> str:
    if entry.get("suppressed"):
        return f'<span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span>'
    shares = entry.get("band_shares") or {}
    h = float(shares.get("High") or 0.0) * 100.0
    m = float(shares.get("Medium") or 0.0) * 100.0
    low = float(shares.get("Low") or 0.0) * 100.0
    if h == 0.0 and m == 0.0 and low == 0.0:
        return '<span class="chip chip-sup">일부 구간 억제됨</span>'
    return (
        '<div class="stacked-bar" aria-label="위험 구간 비율">'
        f'<div class="bar-high" style="width:{h:.1f}%"></div>'
        f'<div class="bar-med" style="width:{m:.1f}%"></div>'
        f'<div class="bar-low" style="width:{low:.1f}%"></div>'
        "</div>"
    )


def _render_initial_division_table(entries: list[Mapping[str, Any]]) -> str:
    rows_html: list[str] = []
    for item in entries:
        sup = bool(item.get("suppressed"))
        key = esc(item.get("key"))
        if sup:
            rows_html.append(
                f"<tr><td>{key}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                f'<td class="num">-</td><td class="num">-</td><td class="num">-</td>'
                f'<td class="num">-</td><td>{_stacked_bar_html(item)}</td></tr>'
            )
        else:
            bc = item.get("band_counts") or {}
            bs = item.get("band_shares") or {}
            exp_r = item.get("expected_exit_rate")
            rows_html.append(
                f"<tr><td>{key}</td>"
                f'<td class="num">{int(item.get("count") or 0):,}명</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("High"), bs.get("High")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Medium"), bs.get("Medium")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Low"), bs.get("Low")))}</td>'
                f'<td class="num">{esc(format_pct(exp_r))}</td>'
                f"<td>{_stacked_bar_html(item)}</td></tr>"
            )
    return (
        '<div class="table-wrap" id="slice-display">'
        "<table><thead><tr>"
        "<th>구분</th><th class='num'>인원</th><th class='num'>상 (고위험)</th>"
        "<th class='num'>중 (중위험)</th><th class='num'>하 (저위험)</th>"
        "<th class='num'>기대 이직률</th><th>분포</th>"
        "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table></div>"
    )


def _render_funnel_svg(funnel_plot: Mapping[str, Any]) -> str:
    teams = list(funnel_plot.get("teams") or [])
    limits = sorted(list(funnel_plot.get("control_limits") or []), key=lambda x: x["n"])
    org_rate = float(funnel_plot.get("org_rate") or 0.0)

    w, h = 740, 340
    pad_l, pad_r, pad_t, pad_b = 62, 24, 24, 48
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    max_n = max(
        [int(t["n"]) for t in teams] + [int(c["n"]) for c in limits] + [30]
    )
    max_rate = max(
        [float(t.get("expected_exit_rate") or 0.0) for t in teams]
        + [float(c.get("high_998") or 0.0) for c in limits]
        + [org_rate * 2.0, 0.25]
    )
    max_rate = min(1.0, max(0.10, max_rate * 1.12))

    def sx(n_val: float) -> float:
        if max_n <= 0:
            return float(pad_l)
        return pad_l + (min(float(max_n), max(0.0, n_val)) / float(max_n)) * plot_w

    def sy(rate_val: float) -> float:
        clamped = min(max_rate, max(0.0, rate_val))
        return pad_t + (1.0 - (clamped / max_rate)) * plot_h

    parts: list[str] = [
        f'<svg class="funnel-svg" viewBox="0 0 {w} {h}" role="img" aria-label="Spiegelhalter Funnel Plot">',
        "<title>Spiegelhalter 팀별 기대 이직률 관리도 (Funnel Plot)</title>",
        "<desc>각 팀(5명 이상)의 인원 수 대비 기대 이직률과 95% 및 99.8% 이항 관리선</desc>",
    ]

    # Grid lines and Y axis ticks
    for step in range(5):
        frac = step / 4.0
        r_val = max_rate * frac
        y_pos = sy(r_val)
        parts.append(
            f'<line x1="{pad_l}" y1="{y_pos:.1f}" x2="{w - pad_r}" y2="{y_pos:.1f}" '
            'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{pad_l - 8}" y="{y_pos + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="#475569">{r_val * 100.0:.0f}%</text>'
        )

    # X axis ticks
    for step in range(6):
        n_tick = int(round(max_n * (step / 5.0)))
        x_pos = sx(float(n_tick))
        parts.append(
            f'<text x="{x_pos:.1f}" y="{h - pad_b + 18}" text-anchor="middle" '
            f'font-size="11" fill="#475569">{n_tick}명</text>'
        )

    # Axes
    parts.append(
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{h - pad_b}" stroke="#64748b" stroke-width="1.2"/>'
    )
    parts.append(
        f'<line x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" y2="{h - pad_b}" stroke="#64748b" stroke-width="1.2"/>'
    )

    # Org mean line
    y_org = sy(org_rate)
    parts.append(
        f'<line x1="{pad_l}" y1="{y_org:.1f}" x2="{w - pad_r}" y2="{y_org:.1f}" '
        'stroke="#1d4ed8" stroke-width="1.5" stroke-dasharray="6,4"/>'
    )

    # 95% and 99.8% control curves
    if limits:
        for key, stroke, dash in (
            ("high_95", "#d97706", "5,4"),
            ("low_95", "#d97706", "5,4"),
            ("high_998", "#dc2626", ""),
            ("low_998", "#dc2626", ""),
        ):
            pts = " ".join(f"{sx(float(c['n'])):.1f},{sy(float(c[key])):.1f}" for c in limits)
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(
                f'<polyline fill="none" stroke="{stroke}" stroke-width="1.5"{dash_attr} points="{pts}"/>'
            )

    # Team circles
    for t in teams:
        cx = sx(float(t["n"]))
        cy = sy(float(t["expected_exit_rate"]))
        label = f"{t['division_name']} / {t['org_unit_name']} ({int(t['n'])}명, {float(t['expected_exit_rate'])*100:.1f}%)"
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="5.5" fill="#2563eb" fill-opacity="0.82" '
            f'stroke="#ffffff" stroke-width="1.2"><title>{esc(label)}</title></circle>'
        )
        parts.append(
            f'<text x="{cx + 8:.1f}" y="{cy + 4:.1f}" font-size="10.5" fill="#0f172a">{esc(t["org_unit_name"])}</text>'
        )

    parts.append(
        f'<text x="{w / 2:.1f}" y="{h - 8}" text-anchor="middle" font-size="11.5" fill="#475569">팀 인원 수 (명)</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _render_funnel_and_team_section(
    funnel_plot: Mapping[str, Any] | None,
    org_unit_entries: list[Mapping[str, Any]],
) -> str:
    if funnel_plot is None:
        return ""

    funnel_by_key: dict[tuple[str, str], Mapping[str, Any]] = {
        (str(t["division_name"]), str(t["org_unit_name"])): t
        for t in (funnel_plot.get("teams") or [])
    }
    sup_count = int(funnel_plot.get("suppressed_team_count") or 0)
    org_rate = float(funnel_plot.get("org_rate") or 0.0)

    table_rows: list[str] = []
    for unit in org_unit_entries:
        div = str(unit.get("division_name") or "")
        team = str(unit.get("org_unit_name") or unit.get("key") or "")
        if unit.get("suppressed"):
            table_rows.append(
                f"<tr><td>{esc(div)}</td><td>{esc(team)}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td></tr>'
            )
        else:
            ft = funnel_by_key.get((div, team))
            if ft is not None:
                exp_str = f"{float(ft['expected_exits']):.2f}명 ({int(round(ft['ci_low']))}–{int(round(ft['ci_high']))}명)"
            else:
                exp_val = unit.get("expected_exits")
                exp_str = f"{float(exp_val):.2f}명" if exp_val is not None else "-"
            bc = unit.get("band_counts") or {}
            bs = unit.get("band_shares") or {}
            table_rows.append(
                f"<tr><td>{esc(div)}</td><td>{esc(team)}</td>"
                f'<td class="num">{int(unit.get("count") or 0):,}명</td>'
                f'<td class="num">{esc(exp_str)}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("High"), bs.get("High")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Medium"), bs.get("Medium")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Low"), bs.get("Low")))}</td></tr>'
            )

    svg_html = _render_funnel_svg(funnel_plot)
    return (
        '<section class="section-card" id="funnel-plot">'
        '<h2 class="section-title">팀별 기대 이직률 관리도 (Spiegelhalter Funnel Plot)</h2>'
        f'<p class="section-desc">조직 평균 기대 이직률 {org_rate * 100.0:.1f}% 기준 · '
        "95% 점선(주황) 및 99.8% 실선(빨강) 이항 관리선 (Spiegelhalter 2005). "
        f"5명 미만 또는 보완억제 팀 {sup_count}개는 표와 그래프에서 제외됩니다.</p>"
        f'<div class="svg-wrap">{svg_html}</div>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>본부</th><th>팀</th><th class='num'>인원</th>"
        "<th class='num'>기대 이직 인원 (95% 포아송-이항 구간)</th>"
        "<th class='num'>상</th><th class='num'>중</th><th class='num'>하</th>"
        "</tr></thead><tbody>"
        + "".join(table_rows)
        + "</tbody></table></div></section>"
    )


def _render_replacement_cost_section(
    replacement_cost: Mapping[str, Any] | None,
    *,
    horizon_days: int,
    annual_rate: float | None,
) -> str:
    rate_str = f"{float(annual_rate) * 100.0:.1f}" if annual_rate is not None else "-"
    horizon_label = (
        f"향후 {int(horizon_days)}일 시나리오 "
        f"(입력 연간 이직률 {rate_str}% 기반 모델 추정치 · 예측치가 아님)"
    )

    if replacement_cost is None or not replacement_cost.get("available"):
        notice = (
            replacement_cost.get("notice")
            if isinstance(replacement_cost, Mapping) and replacement_cost.get("notice")
            else "연봉 데이터가 없어 대체비용 시나리오를 표시하지 않습니다."
        )
        return (
            '<section class="section-card" id="replacement-cost">'
            '<h2 class="section-title">대체비용 시나리오 (D32)</h2>'
            f'<p class="section-desc">{esc(horizon_label)}</p>'
            f'<div class="banner banner-fallback">{esc(notice)}</div>'
            "</section>"
        )

    org_rc = replacement_cost.get("org") or {}
    org_base = float(org_rc.get("cost_base_krw") or 0.0)
    sal_cnt = int(replacement_cost.get("salaried_count") or 0)
    scored_cnt = int(replacement_cost.get("scored_count") or 0)

    coverage_html = ""
    if sal_cnt < scored_cnt:
        coverage_html = (
            f'<div class="banner banner-limit">연봉 보유 기준: '
            f'<strong>연봉 보유 {sal_cnt:,} / {scored_cnt:,}명 기준</strong> '
            f'({esc(replacement_cost.get("coverage_label"))})</div>'
        )

    scenario_cards: list[str] = []
    for spec in replacement_cost.get("scenario_specs") or ():
        pct = int(spec["pct"])
        label = _SCENARIO_KO_LABELS.get(pct, f"{pct}% ({spec.get('citation', '')})")
        amt_str = format_krw_million(org_base * (pct / 100.0))
        scenario_cards.append(
            '<div class="cost-card">'
            f'<div class="kpi-label">{esc(label)}</div>'
            f'<div class="kpi-value">{esc(amt_str)}</div>'
            f'<div class="kpi-sub">출처: {esc(spec.get("citation"))}</div>'
            "</div>"
        )
    default_custom_amt = format_krw_million(org_base * 0.33)
    scenario_cards.append(
        '<div class="cost-card">'
        '<div class="kpi-label">HR 사용자 입력 배수 (<span id="custom-pct-label">33</span>%)</div>'
        f'<div class="kpi-value" id="org-custom-cost">{esc(default_custom_amt)}</div>'
        '<div class="kpi-sub">0–300% 범위 자동 제한 · 백만원 단위 반올림</div>'
        "</div>"
    )

    div_rows: list[str] = []
    for d in replacement_cost.get("divisions") or ():
        dname = str(d.get("division_name") or "")
        if d.get("suppressed"):
            div_rows.append(
                f"<tr><td>{esc(dname)}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td></tr>'
            )
        else:
            dbase = float(d.get("cost_base_krw") or 0.0)
            dsal = int(d.get("salaried_count") or 0)
            dscored = int(d.get("scored_count") or 0)
            div_rows.append(
                f"<tr><td>{esc(dname)}</td>"
                f'<td class="num">{dsal:,} / {dscored:,}명</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 0.20))}</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 0.33))}</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 1.00))}</td>'
                f'<td class="num rc-div-custom" data-division="{esc(dname)}">{esc(format_krw_million(dbase * 0.33))}</td></tr>'
            )

    return (
        '<section class="section-card" id="replacement-cost">'
        '<h2 class="section-title">대체비용 시나리오 (D32 · 조직 전체 및 1차원 본부 한정)</h2>'
        f'<p class="section-desc"><strong>{esc(horizon_label)}</strong> · '
        "미국 연구 출처별 20%·33%·100% 시나리오이며, 팀 및 세부 교차표에서는 제공하지 않습니다.</p>"
        f"{coverage_html}"
        f'<div class="cost-grid">{"".join(scenario_cards)}</div>'
        '<div class="cost-input-row">'
        '<label for="custom-cost-pct"><strong>HR 직접 입력 대체비용 비율 (%):</strong></label>'
        '<input id="custom-cost-pct" type="number" min="0" max="300" step="1" value="33">'
        '<span class="kpi-sub">0~300% 범위로 제한되며 빈 값·음수·비수치 입력은 무시됩니다 (1,000,000원 단위 반올림).</span>'
        "</div>"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>본부</th><th class='num'>연봉 보유 / 평가 인원</th>"
        "<th class='num'>20% (CAP)</th><th class='num'>33% (Work Inst.)</th>"
        "<th class='num'>100% (Gallup)</th><th class='num'>사용자 입력 (<span id='custom-pct-col'>33</span>%)</th>"
        "</tr></thead><tbody>"
        + "".join(div_rows)
        + "</tbody></table></div></section>"
    )


def _render_driver_themes_section(
    driver_themes: list[Mapping[str, Any]] | None,
    driver_titles: Mapping[str, str] | None,
) -> str:
    if not driver_themes:
        return ""
    titles = driver_titles or {}
    rows: list[str] = []
    for item in driver_themes:
        sid = str(item.get("signal_id") or "")
        kind_ko = "개선 가능 요인" if item.get("kind") == "actionable" else "상황 맥락 요인"
        label = titles.get(sid, sid)
        if item.get("suppressed"):
            rows.append(
                f"<tr><td><strong>{esc(label)}</strong> <span class='chip chip-info'>{esc(sid)}</span></td>"
                f"<td>{esc(kind_ko)}</td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                "<td>-</td></tr>"
            )
        else:
            cnt = int(item.get("count") or 0)
            share = float(item.get("share") or 0.0)
            rows.append(
                f"<tr><td><strong>{esc(label)}</strong> <span class='chip chip-info'>{esc(sid)}</span></td>"
                f"<td>{esc(kind_ko)}</td>"
                f'<td class="num">{cnt:,}명 ({share * 100.0:.1f}%)</td>'
                f'<td><div class="theme-bar-track"><div class="theme-bar-fill" style="width:{min(100.0, share * 100.0):.1f}%"></div></div></td></tr>'
            )
    return (
        '<section class="section-card" id="driver-themes">'
        '<h2 class="section-title">조직 전반 주요 위험 요인 분포</h2>'
        '<p class="section-desc">5명 미만 또는 (전체 - 해당 인원) &lt; 5명 요인은 억제됩니다.</p>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>요인</th><th>구분</th><th class='num'>해당 인원 (비율)</th><th>비중</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div></section>"
    )


_ORG_INLINE_JS: str = """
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

  function makeSupChip() {
    return makeEl("span", "chip chip-sup", SUP_TEXT);
  }

  function fmtCountShare(c, s) {
    if (c === null || c === undefined || s === null || s === undefined) return "억제됨";
    return Number(c).toLocaleString("ko-KR") + "명 (" + (Number(s) * 100).toFixed(1) + "%)";
  }

  function makeStackedBar(item) {
    if (item.suppressed) return makeSupChip();
    var shares = item.band_shares || {};
    var h = Number(shares.High || 0) * 100;
    var m = Number(shares.Medium || 0) * 100;
    var l = Number(shares.Low || 0) * 100;
    if (h === 0 && m === 0 && l === 0) {
      return makeEl("span", "chip chip-sup", "일부 구간 억제됨");
    }
    var wrap = makeEl("div", "stacked-bar");
    var bh = makeEl("div", "bar-high"); bh.style.width = h.toFixed(1) + "%";
    var bm = makeEl("div", "bar-med"); bm.style.width = m.toFixed(1) + "%";
    var bl = makeEl("div", "bar-low"); bl.style.width = l.toFixed(1) + "%";
    wrap.appendChild(bh); wrap.appendChild(bm); wrap.appendChild(bl);
    return wrap;
  }

  function renderSlice(sliceKey) {
    var container = document.getElementById("slice-display");
    if (!container) return;
    while (container.firstChild) container.removeChild(container.firstChild);

    var s1d = DATA.slices_1d || {};
    var s2d = DATA.slices_2d_division || {};
    var table = document.createElement("table");
    var thead = document.createElement("thead");
    var tbody = document.createElement("tbody");

    if (s1d[sliceKey]) {
      var hr = document.createElement("tr");
      var headers = sliceKey === "org_unit"
        ? ["본부", "팀", "인원", "상 (고위험)", "중 (중위험)", "하 (저위험)", "기대 이직률", "분포"]
        : ["구분", "인원", "상 (고위험)", "중 (중위험)", "하 (저위험)", "기대 이직률", "분포"];
      for (var i = 0; i < headers.length; i++) {
        var th = makeEl("th", (i >= (sliceKey === "org_unit" ? 2 : 1) && i < headers.length - 1) ? "num" : "", headers[i]);
        hr.appendChild(th);
      }
      thead.appendChild(hr);
      var rows = s1d[sliceKey];
      for (var r = 0; r < rows.length; r++) {
        var item = rows[r];
        var tr = document.createElement("tr");
        if (sliceKey === "org_unit") {
          tr.appendChild(makeEl("td", "", item.division_name || ""));
          tr.appendChild(makeEl("td", "", item.org_unit_name || item.key || ""));
        } else {
          tr.appendChild(makeEl("td", "", item.key || ""));
        }
        if (item.suppressed) {
          var tdSup = makeEl("td", "num"); tdSup.appendChild(makeSupChip());
          tr.appendChild(tdSup);
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
        } else {
          var bc = item.band_counts || {};
          var bs = item.band_shares || {};
          tr.appendChild(makeEl("td", "num", Number(item.count || 0).toLocaleString("ko-KR") + "명"));
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.High, bs.High)));
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.Medium, bs.Medium)));
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.Low, bs.Low)));
          tr.appendChild(makeEl("td", "num", item.expected_exit_rate !== null && item.expected_exit_rate !== undefined
            ? (Number(item.expected_exit_rate) * 100).toFixed(1) + "%" : "-"));
        }
        var tdBar = document.createElement("td");
        tdBar.appendChild(makeStackedBar(item));
        tr.appendChild(tdBar);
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
            td2.appendChild(makeSupChip());
          } else {
            var cbc = cell.band_counts || {};
            var highTxt = cbc.High !== null && cbc.High !== undefined ? " · 상 " + cbc.High + "명" : "";
            td2.textContent = Number(cell.count || 0).toLocaleString("ko-KR") + "명 (" +
              (Number(cell.expected_exit_rate || 0) * 100).toFixed(1) + "%" + highTxt + ")";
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

  var tabBtns = document.querySelectorAll(".tab-btn");
  for (var b = 0; b < tabBtns.length; b++) {
    tabBtns[b].addEventListener("click", function(ev) {
      var target = ev.currentTarget;
      for (var k = 0; k < tabBtns.length; k++) tabBtns[k].classList.remove("active");
      target.classList.add("active");
      renderSlice(target.getAttribute("data-slice"));
    });
  }

  function fmtKrwMillion(raw) {
    if (raw === null || raw === undefined || !Number.isFinite(raw)) return "억제됨";
    var rounded = Math.round(raw / 1000000) * 1000000;
    var millions = Math.round(rounded / 1000000);
    return rounded.toLocaleString("ko-KR") + "원 (" + millions.toLocaleString("ko-KR") + "백만원)";
  }

  var pctInput = document.getElementById("custom-cost-pct");
  if (pctInput && DATA.replacement_cost && DATA.replacement_cost.available) {
    var rcData = DATA.replacement_cost;
    var divMap = {};
    var divs = rcData.divisions || [];
    for (var d = 0; d < divs.length; d++) {
      divMap[divs[d].division_name] = divs[d];
    }
    pctInput.addEventListener("input", function() {
      var rawVal = String(pctInput.value || "").trim();
      if (!rawVal) return;
      var parsed = Number(rawVal);
      if (!Number.isFinite(parsed) || parsed < 0) return;
      var clamped = Math.min(300, Math.max(0, parsed));
      var lbl1 = document.getElementById("custom-pct-label");
      var lbl2 = document.getElementById("custom-pct-col");
      if (lbl1) lbl1.textContent = String(clamped);
      if (lbl2) lbl2.textContent = String(clamped);

      var orgEl = document.getElementById("org-custom-cost");
      if (orgEl && rcData.org && rcData.org.cost_base_krw !== null) {
        orgEl.textContent = fmtKrwMillion(Number(rcData.org.cost_base_krw) * (clamped / 100));
      }
      var divEls = document.querySelectorAll(".rc-div-custom");
      for (var i = 0; i < divEls.length; i++) {
        var dname = divEls[i].getAttribute("data-division");
        var rec = divMap[dname];
        if (rec && !rec.suppressed && rec.cost_base_krw !== null) {
          divEls[i].textContent = fmtKrwMillion(Number(rec.cost_base_krw) * (clamped / 100));
        }
      }
    });
  }
})();
""".strip()


def render_org_dashboard(
    safe_summary: Mapping[str, Any],
    *,
    replacement_cost: Mapping[str, Any] | None = None,
    band_tie_info: Mapping[str, Any] | None = None,
    build_time: str = "",
    narrative_text: str | None = None,
    driver_titles: Mapping[str, str] | None = None,
) -> str:
    """Render self-contained Korean organization risk dashboard HTML (FR-32..FR-36a)."""
    mode = str(safe_summary.get("mode") or "full")
    if mode == "fallback":
        raise ValueError("Cannot render full org dashboard in fallback mode; use render_fallback_dashboard.")

    as_of_str = str(safe_summary.get("as_of_date") or "")
    horizon_days = int(safe_summary.get("horizon_days") or 180)
    annual_rate = safe_summary.get("annual_rate")
    rate_pct_str = f"{float(annual_rate) * 100.0:.1f}%" if annual_rate is not None else "-"
    model_version = str(safe_summary.get("model_version") or "scorecard-v1")
    model_family = str(safe_summary.get("model_family") or "-")
    holdout_status = str(safe_summary.get("holdout_status") or "")
    not_validated = bool(safe_summary.get("not_validated_banner"))
    survey_active = bool(safe_summary.get("survey_variant_active"))

    status_badge = "미검증 (--dev)" if not_validated else ("검증 통과" if holdout_status == "passed" else holdout_status)
    survey_note = "식별 설문 모델 적용" if survey_active else "기본 모델 (개별 설문 미사용)"

    key_counts = safe_summary.get("key_counts") or {}
    scored_cnt = key_counts.get("scored")
    on_leave_cnt = int(key_counts.get("on_leave") or 0)
    band_counts = key_counts.get("band_counts") or {}
    band_shares = key_counts.get("band_shares") or {}
    contract_ends = key_counts.get("contract_ends") or {}

    tie_info = dict(band_tie_info or {})
    ties_high = int(tie_info.get("ties_placed_lower_high") or 0)
    ties_med = int(tie_info.get("ties_placed_lower_medium") or 0)
    top_tie_banner = bool(tie_info.get("top_tie_banner"))

    dev_banner_html = ""
    if not_validated:
        dev_banner_html = (
            '<div class="banner banner-warn">'
            "미검증 (--dev): 홀드아웃 검증 결과가 확인되지 않은 개발 모드 실행입니다. 운영 의사결정에 사용할 수 없습니다."
            "</div>"
        )

    top_tie_html = ""
    if top_tie_banner:
        top_tie_html = (
            '<div class="banner banner-warn">'
            "최상위 점수 동점자 비중이 전체의 10%를 초과하여, 해당 최상위 동점자 그룹 전체를 '상' 구간으로 배정했습니다 (D30)."
            "</div>"
        )

    # Contract ends display (FR-9)
    if contract_ends.get("suppressed"):
        ce_display = SUPPRESSED_LABEL_KO
    else:
        ce_val = contract_ends.get("count")
        ce_display = f"{int(ce_val or 0):,}명"

    scored_display = SUPPRESSED_LABEL_KO if scored_cnt is None else f"{int(scored_cnt):,}명"

    kpi_html = (
        '<section class="section-card">'
        '<h2 class="section-title">핵심 요약 지표 (KPI)</h2>'
        '<p class="section-desc">모든 위험 구간 비율 옆에 실제 인원수를 병기하며, 휴직자(D24)와 계약만료 예정(FR-9)은 자발적 이직 위험 모수에서 분리됩니다.</p>'
        '<div class="kpi-grid">'
        f'<div class="kpi-card"><div class="kpi-label">평가 대상 재직 인원</div><div class="kpi-value">{esc(scored_display)}</div><div class="kpi-sub">휴직 제외 {on_leave_cnt:,}명 (D24)</div></div>'
        f'<div class="kpi-card"><div class="kpi-label"><span class="chip chip-high">상</span> 고위험 (상위 10% 기준)</div><div class="kpi-value">{esc(format_count_with_share(band_counts.get("High"), band_shares.get("High"), suppressed_label=SUPPRESSED_LABEL_KO))}</div><div class="kpi-sub">경계 동점 하향(상→중): {ties_high:,}명</div></div>'
        f'<div class="kpi-card"><div class="kpi-label"><span class="chip chip-med">중</span> 중위험 (차상위 20% 기준)</div><div class="kpi-value">{esc(format_count_with_share(band_counts.get("Medium"), band_shares.get("Medium"), suppressed_label=SUPPRESSED_LABEL_KO))}</div><div class="kpi-sub">경계 동점 하향(중→하): {ties_med:,}명</div></div>'
        f'<div class="kpi-card"><div class="kpi-label"><span class="chip chip-low">하</span> 저위험 (나머지 70% 기준)</div><div class="kpi-value">{esc(format_count_with_share(band_counts.get("Low"), band_shares.get("Low"), suppressed_label=SUPPRESSED_LABEL_KO))}</div><div class="kpi-sub">동점자 하향 배치 규칙(D30) 적용</div></div>'
        f'<div class="kpi-card"><div class="kpi-label">계약만료 예정 (별도 항목 · FR-9)</div><div class="kpi-value">{esc(ce_display)}</div><div class="kpi-sub">향후 {horizon_days}일 내 · 위험 점수 미포함</div></div>'
        "</div>"
        f"{top_tie_html}"
        "</section>"
    )

    suppressed_slices = safe_summary.get("suppressed_slices") or {}
    slices_1d = copy.deepcopy(suppressed_slices.get("slices_1d") or {})
    slices_2d_div = copy.deepcopy(suppressed_slices.get("slices_2d_division") or {})
    funnel_plot = copy.deepcopy(suppressed_slices.get("funnel_plot"))
    driver_themes = copy.deepcopy(safe_summary.get("driver_themes"))

    # Sanitize replacement_cost strictly to org + 1D divisions ONLY (D32 commit 489cf8b)
    rc_embedded: dict[str, Any] | None = None
    if isinstance(replacement_cost, Mapping):
        rc_embedded = {
            "available": bool(replacement_cost.get("available")),
            "notice": replacement_cost.get("notice"),
            "horizon_days": int(replacement_cost.get("horizon_days") or horizon_days),
            "annual_rate": replacement_cost.get("annual_rate"),
            "scenarios": list(replacement_cost.get("scenarios") or [20, 33, 100]),
            "scenario_citations": dict(replacement_cost.get("scenario_citations") or {}),
            "scenario_specs": [dict(s) for s in (replacement_cost.get("scenario_specs") or ())],
            "clamp_min_pct": int(replacement_cost.get("clamp_min_pct") or 0),
            "clamp_max_pct": int(replacement_cost.get("clamp_max_pct") or 300),
            "round_unit_krw": int(replacement_cost.get("round_unit_krw") or 1_000_000),
            "scored_count": replacement_cost.get("scored_count"),
            "salaried_count": replacement_cost.get("salaried_count"),
            "coverage_label": replacement_cost.get("coverage_label"),
            "org": copy.deepcopy(replacement_cost.get("org")),
            "divisions": copy.deepcopy(replacement_cost.get("divisions") or []),
        }

    tab_buttons = []
    for idx, (skey, slabel) in enumerate(_1D_TABS + _2D_TABS):
        active_cls = " active" if idx == 0 else ""
        tab_buttons.append(
            f'<button type="button" class="tab-btn{active_cls}" data-slice="{esc(skey)}">{esc(slabel)}</button>'
        )

    slice_explorer_html = (
        '<section class="section-card" id="slice-explorer">'
        '<h2 class="section-title">사전 집계 조직·속성별 위험 분포 탐색 (D7 · FR-33~35)</h2>'
        '<p class="section-desc">1차원 속성 및 본부 단위 2차원 교차집계만 사전 계산되어 포함되며(팀 내부 2차원 교차 필터 미제공), 5명 미만 또는 보완억제 셀은 숨김 처리됩니다.</p>'
        f'<div class="tabs">{"".join(tab_buttons)}</div>'
        f'{_render_initial_division_table(list(slices_1d.get("division") or []))}'
        "</section>"
    )

    funnel_html = _render_funnel_and_team_section(funnel_plot, list(slices_1d.get("org_unit") or []))
    rc_html = _render_replacement_cost_section(
        rc_embedded, horizon_days=horizon_days, annual_rate=annual_rate
    )
    themes_html = _render_driver_themes_section(driver_themes, driver_titles)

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
        '<h2 class="section-title">조직 요약 서술 (Safe Summary 기반)</h2>'
        '<p class="section-desc">수치 일치 및 금지 표현 검증(FR-43)을 통과한 조직 단위 요약만 표시됩니다.</p>'
        f"{nar_inner}"
        "</section>"
    )

    header_html = (
        '<header class="header-card">'
        '<div class="header-top">'
        "<div>"
        '<h1 class="header-title">HR Insight 조직 인력 유지 위험 대시보드</h1>'
        '<p class="header-subtitle">집계 전용 · 개인 식별정보 및 개별 점수 미포함</p>'
        "</div>"
        '<span class="scope-pill">HR 부서 내부 전용</span>'
        "</div>"
        '<div class="meta-strip">'
        f'<span class="meta-item">기준일: <strong>{esc(as_of_str)}</strong></span>'
        f'<span class="meta-item">생성 시각: <strong>{esc(build_time or "-")}</strong></span>'
        f'<span class="meta-item">예측 기간: <strong>향후 {horizon_days}일</strong></span>'
        f'<span class="meta-item">입력 연간 이직률: <strong>{esc(rate_pct_str)}</strong></span>'
        f'<span class="meta-item">모델: <strong>{esc(model_version)} ({esc(model_family)})</strong></span>'
        f'<span class="meta-item">검증 상태: <strong>{esc(status_badge)}</strong></span>'
        f'<span class="meta-item">설문 설정: <strong>{esc(survey_note)}</strong></span>'
        "</div>"
        "</header>"
        f'<div class="banner banner-limit">{esc(USAGE_LIMIT_KO)}</div>'
        f"{dev_banner_html}"
    )

    body_html = (
        '<main class="container">\n'
        f"{header_html}\n"
        f"{kpi_html}\n"
        f"{slice_explorer_html}\n"
        f"{funnel_html}\n"
        f"{rc_html}\n"
        f"{themes_html}\n"
        f"{narrative_section_html}\n"
        '<footer class="footer-note">HR Insight v1 · 로컬 전용 정적 HTML · 외부 네트워크 통신 차단</footer>\n'
        "</main>"
    )

    embedded_data: dict[str, Any] = {
        "mode": mode,
        "as_of_date": as_of_str,
        "horizon_days": horizon_days,
        "annual_rate": annual_rate,
        "model_version": model_version,
        "model_family": model_family,
        "holdout_status": holdout_status,
        "not_validated_banner": not_validated,
        "survey_variant_active": survey_active,
        "key_counts": copy.deepcopy(key_counts),
        "band_tie_info": {
            "ties_placed_lower_high": ties_high,
            "ties_placed_lower_medium": ties_med,
            "top_tie_banner": top_tie_banner,
        },
        "slices_1d": slices_1d,
        "slices_2d_division": slices_2d_div,
        "funnel_plot": funnel_plot,
        "driver_themes": driver_themes,
        "replacement_cost": rc_embedded,
    }

    return render_html_document(
        title=f"HR Insight 조직 대시보드 ({as_of_str})",
        body_html=body_html,
        embedded_data=embedded_data,
        inline_js=_ORG_INLINE_JS,
    )
