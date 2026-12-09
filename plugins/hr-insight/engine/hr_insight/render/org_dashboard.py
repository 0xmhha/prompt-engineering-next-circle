"""Self-contained Korean organization risk infographic dashboard renderer (FR-32..FR-36a, D25, D30, D32, D33)."""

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
    format_heatmap_metric,
    format_krw_million,
    format_narrative_paragraphs,
    format_pct,
    heatmap_cell_level,
    render_heatmap_legend_html,
    render_html_document,
    render_monthly_overtime_svg,
    render_survey_bars_html,
    theme_toggle_button_html,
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
    20: "20% · CAP 2012 (중앙값 21%, 5만 달러 미만 20%)",
    33: "33% · Work Institute 33%",
    100: "100% · Gallup 0.5–2배 (0.5–2 times salary)",
}

_BAND_KO: dict[str, str] = {"High": "상", "Medium": "중", "Low": "하"}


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


def _org_stacked_bar_html(entry: Mapping[str, Any]) -> str:
    if entry.get("suppressed"):
        return f'<span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span>'
    bc = entry.get("band_counts") or {}
    shares = entry.get("band_shares") or {}
    h = float(shares.get("High") or 0.0) * 100.0
    m = float(shares.get("Medium") or 0.0) * 100.0
    low = float(shares.get("Low") or 0.0) * 100.0
    if bc.get("High") is None and bc.get("Medium") is None and bc.get("Low") is None:
        return '<span class="chip chip-sup">일부 구간 억제됨</span>'
    n_tot = int(entry.get("count") or 0)
    tip_h = f"상 {bc.get('High', 0)}명 / {n_tot}명 ({h:.1f}%)" if bc.get("High") is not None else "상: 억제됨"
    tip_m = f"중 {bc.get('Medium', 0)}명 / {n_tot}명 ({m:.1f}%)" if bc.get("Medium") is not None else "중: 억제됨"
    tip_l = f"하 {bc.get('Low', 0)}명 / {n_tot}명 ({low:.1f}%)" if bc.get("Low") is not None else "하: 억제됨"
    return (
        '<div class="org-bars" aria-label="위험 구간 구성비">'
        f'<span class="bar-high" style="width:{h:.2f}%" tabindex="0" data-tip="{esc(tip_h)}"></span>'
        f'<span class="bar-med" style="width:{m:.2f}%" tabindex="0" data-tip="{esc(tip_m)}"></span>'
        f'<span class="bar-low" style="width:{low:.2f}%" tabindex="0" data-tip="{esc(tip_l)}"></span>'
        "</div>"
    )


def _rate_meter_html(rate: float | None, org_rate: float, max_scale: float) -> str:
    if rate is None:
        return "-"
    scale = max(0.15, max_scale, org_rate * 2.0)
    w_pct = max(0.0, min(100.0, (float(rate) / scale) * 100.0))
    ref_pct = max(0.0, min(100.0, (float(org_rate) / scale) * 100.0))
    fill_cls = "rate-meter-fill"
    tip = f"기대 이직률 {float(rate) * 100.0:.1f}% (전사 평균 {org_rate * 100.0:.1f}%)"
    return (
        f'<span class="rate-meter" tabindex="0" data-tip="{esc(tip)}">'
        f'<i class="{fill_cls}" style="width:{w_pct:.1f}%"></i>'
        f'<i class="rate-meter-ref" style="left:{ref_pct:.1f}%"></i>'
        "</span>"
        f"{float(rate) * 100.0:.1f}%"
    )


def _render_initial_division_table(entries: list[Mapping[str, Any]], org_rate: float) -> str:
    max_r = max([float(e.get("expected_exit_rate") or 0.0) for e in entries] + [org_rate * 1.6, 0.15])
    rows_html: list[str] = []
    for item in entries:
        sup = bool(item.get("suppressed"))
        key = esc(item.get("key"))
        if sup:
            rows_html.append(
                f"<tr><td><strong>{key}</strong></td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                f"<td>{_org_stacked_bar_html(item)}</td>"
                '<td class="num">-</td><td class="num">-</td><td class="num">-</td>'
                '<td class="num">-</td></tr>'
            )
        else:
            bc = item.get("band_counts") or {}
            bs = item.get("band_shares") or {}
            exp_r = item.get("expected_exit_rate")
            rows_html.append(
                f"<tr><td><strong>{key}</strong></td>"
                f'<td class="num">{int(item.get("count") or 0):,}명</td>'
                f"<td>{_org_stacked_bar_html(item)}</td>"
                f'<td class="num">{esc(format_count_with_share(bc.get("High"), bs.get("High")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Medium"), bs.get("Medium")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Low"), bs.get("Low")))}</td>'
                f'<td class="num">{_rate_meter_html(exp_r, org_rate, max_r)}</td></tr>'
            )
    return (
        '<div class="table-wrap" id="slice-display">'
        "<table><thead><tr>"
        "<th>구분</th><th class='num'>인원</th><th>위험 구성</th>"
        "<th class='num'>상 (고위험)</th><th class='num'>중 (중위험)</th><th class='num'>하 (저위험)</th>"
        "<th class='num'>기대 이직률 (전사 기준선)</th>"
        "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table></div>"
    )


def _render_funnel_svg(funnel_plot: Mapping[str, Any]) -> str:
    teams = list(funnel_plot.get("teams") or [])
    limits = sorted(list(funnel_plot.get("control_limits") or []), key=lambda x: x["n"])
    org_rate = float(funnel_plot.get("org_rate") or 0.0)

    w, h = 860, 360
    pad_l, pad_r, pad_t, pad_b = 58, 100, 26, 48
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    team_ns = [int(t["n"]) for t in teams]
    max_team_n = max(team_ns, default=25)
    min_team_n = min(team_ns, default=5)
    x_min = max(0, min_team_n - 3)
    x_max = max(x_min + 10, int(max_team_n + max(3, round(max_team_n * 0.16))))

    visible_limits = [c for c in limits if x_min <= float(c["n"]) <= x_max]
    # Also compute dense smooth control curve across [max(2, x_min), x_max] from existing org_rate
    import math
    import statistics as _stats

    norm = _stats.NormalDist()
    z95 = norm.inv_cdf(0.975)
    z998 = norm.inv_cdf(0.999)
    curve_ns = sorted({max(2, x_min), x_max} | set(range(max(2, x_min), x_max + 1)) | {int(c["n"]) for c in visible_limits})
    smooth_limits: list[dict[str, float]] = []
    for n_val in curve_ns:
        se = math.sqrt((org_rate * (1.0 - org_rate)) / n_val) if 0.0 < org_rate < 1.0 else 0.0
        smooth_limits.append(
            {
                "n": float(n_val),
                "low_95": max(0.0, min(1.0, org_rate - z95 * se)),
                "high_95": max(0.0, min(1.0, org_rate + z95 * se)),
                "low_998": max(0.0, min(1.0, org_rate - z998 * se)),
                "high_998": max(0.0, min(1.0, org_rate + z998 * se)),
            }
        )

    # Set Y-axis around actual team rates + 95% limit so points spread comfortably (clip extreme 99.8% spikes)
    team_max_r = max([float(t.get("expected_exit_rate") or 0.0) for t in teams] + [org_rate])
    mid_n = max(5, int(round((min_team_n + max_team_n) / 2.0)))
    se_mid = math.sqrt((org_rate * (1.0 - org_rate)) / mid_n) if 0.0 < org_rate < 1.0 else 0.0
    max_rate = max(team_max_r * 1.45, org_rate + z95 * se_mid * 1.15, 0.20)
    max_rate = min(1.0, math.ceil(max_rate * 20.0) / 20.0)

    def sx(n_val: float) -> float:
        span = max(1.0, float(x_max - x_min))
        return pad_l + ((min(float(x_max), max(float(x_min), n_val)) - x_min) / span) * plot_w

    def sy(rate_val: float) -> float:
        clamped = min(max_rate, max(0.0, rate_val))
        return pad_t + (1.0 - (clamped / max_rate)) * plot_h

    parts: list[str] = [
        f'<svg class="funnel-svg" viewBox="0 0 {w} {h}" role="img" aria-label="Spiegelhalter 팀별 기대 이직률 관리도">',
        "<title>Spiegelhalter 팀별 기대 이직률 관리도 (Funnel Plot)</title>",
        "<desc>각 팀의 인원 수 대비 기대 이직률과 95% 및 99.8% 이항 관리선</desc>",
        f'<defs><clipPath id="funnel-plot-clip"><rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}"/></clipPath></defs>',
    ]

    for step in range(5):
        r_val = max_rate * (step / 4.0)
        y_pos = sy(r_val)
        parts.append(
            f'<line class="gridline" x1="{pad_l}" y1="{y_pos:.1f}" x2="{w - pad_r}" y2="{y_pos:.1f}"/>'
        )
        parts.append(
            f'<text class="axis-tick" x="{pad_l - 8}" y="{y_pos + 4:.1f}" text-anchor="end">{r_val * 100.0:.0f}%</text>'
        )

    for step in range(6):
        n_tick = int(round(x_min + (x_max - x_min) * (step / 5.0)))
        x_pos = sx(float(n_tick))
        parts.append(
            f'<text class="axis-tick" x="{x_pos:.1f}" y="{h - pad_b + 18}" text-anchor="middle">{n_tick}명</text>'
        )

    parts.append(
        f'<line class="axis-line" x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{h - pad_b}"/>'
    )
    parts.append(
        f'<line class="axis-line" x1="{pad_l}" y1="{h - pad_b}" x2="{w - pad_r}" y2="{h - pad_b}"/>'
    )

    y_org = sy(org_rate)
    parts.append(
        f'<line x1="{pad_l}" y1="{y_org:.1f}" x2="{w - pad_r}" y2="{y_org:.1f}" '
        'stroke="var(--accent)" stroke-width="1.5" stroke-dasharray="6,4"/>'
    )
    parts.append(
        f'<text class="axis-tick" x="{w - pad_r + 8}" y="{y_org + 3.5:.1f}">전사 {org_rate * 100.0:.1f}%</text>'
    )

    if smooth_limits:
        parts.append('<g clip-path="url(#funnel-plot-clip)">')
        for key, stroke, dash in (
            ("high_95", "var(--med)", "5,4"),
            ("low_95", "var(--med)", "5,4"),
            ("high_998", "var(--high)", ""),
            ("low_998", "var(--high)", ""),
        ):
            pts = " ".join(f"{sx(c['n']):.1f},{sy(c[key]):.1f}" for c in smooth_limits)
            dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
            parts.append(
                f'<polyline fill="none" stroke="{stroke}" stroke-width="1.4"{dash_attr} points="{pts}"/>'
            )
        parts.append("</g>")

    # 2D collision-avoidant label placement across 8 candidate offsets around each dot
    placed_boxes: list[tuple[float, float, float, float]] = []
    sorted_teams = sorted(
        teams,
        key=lambda x: (-float(x.get("expected_exit_rate") or 0.0), int(x.get("n") or 0)),
    )
    for t in sorted_teams:
        cx = sx(float(t["n"]))
        cy = sy(float(t["expected_exit_rate"]))
        rate_f = float(t["expected_exit_rate"])
        exp_f = float(t.get("expected_exits") or 0.0)
        lo_i = int(round(float(t.get("ci_low") or 0.0)))
        hi_i = int(round(float(t.get("ci_high") or 0.0)))
        tip = (
            f"{t['division_name']} / {t['org_unit_name']} ({int(t['n'])}명)\n"
            f"기대 이직률 {rate_f * 100.0:.1f}% · 기대 인원 {exp_f:.2f}명 (95% 구간 {lo_i}–{hi_i}명)"
        )
        dot_cls = "funnel-dot funnel-dot-high" if rate_f >= org_rate * 1.15 else "funnel-dot"
        team_key = f"{t['division_name']}||{t['org_unit_name']}"
        parts.append(
            f'<circle class="{dot_cls}" tabindex="0" cx="{cx:.1f}" cy="{cy:.1f}" r="5.4" '
            f'data-funnel-team="{esc(team_key)}" data-tip="{esc(tip)}" aria-label="{esc(tip)}"><title>{esc(tip)}</title></circle>'
        )

        name_txt = str(t["org_unit_name"])
        lbl_w = max(34.0, len(name_txt) * 10.2)
        lbl_h = 13.0
        candidates = [
            (cx + 9.0, cy - 8.0, "start"),
            (cx + 9.0, cy + 12.0, "start"),
            (cx - 9.0, cy - 8.0, "end"),
            (cx - 9.0, cy + 12.0, "end"),
            (cx + 9.0, cy - 22.0, "start"),
            (cx + 9.0, cy + 25.0, "start"),
            (cx - 9.0, cy - 22.0, "end"),
            (cx - 9.0, cy + 25.0, "end"),
            (cx + 9.0, cy + 38.0, "start"),
            (cx - 9.0, cy - 35.0, "end"),
        ]
        chosen = candidates[0]
        for lx, ly, anchor in candidates:
            x0 = lx if anchor == "start" else lx - lbl_w
            x1 = x0 + lbl_w
            y0 = ly - lbl_h + 2.0
            y1 = ly + 2.0
            if x0 < pad_l + 2 or x1 > w - pad_r - 2 or y0 < pad_t + 2 or y1 > h - pad_b - 2:
                continue
            overlaps = any(
                not (x1 + 3 < bx0 or x0 - 3 > bx1 or y1 + 2 < by0 or y0 - 2 > by1)
                for bx0, by0, bx1, by1 in placed_boxes
            )
            if not overlaps:
                chosen = (lx, ly, anchor)
                break
        lx, ly, anchor = chosen
        x0 = lx if anchor == "start" else lx - lbl_w
        placed_boxes.append((x0, ly - lbl_h + 2.0, x0 + lbl_w, ly + 2.0))
        if abs(ly - cy) > 15.0:
            parts.append(
                f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{lx:.1f}" y2="{ly - 3.5:.1f}" '
                'stroke="var(--line-strong)" stroke-width="0.9"/>'
            )
        parts.append(
            f'<text class="funnel-label" x="{lx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">{esc(name_txt)}</text>'
        )

    parts.append(
        f'<text class="axis-tick" x="{pad_l + plot_w / 2:.1f}" y="{h - 8}" text-anchor="middle">팀 인원 수 (명)</text>'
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
    max_r = max(
        [float(u.get("expected_exit_rate") or 0.0) for u in org_unit_entries if not u.get("suppressed")]
        + [org_rate * 1.6, 0.15]
    )

    sorted_units = sorted(
        org_unit_entries,
        key=lambda u: (
            1 if u.get("suppressed") else 0,
            -float(u.get("expected_exit_rate") or 0.0),
            str(u.get("division_name") or ""),
            str(u.get("org_unit_name") or u.get("key") or ""),
        ),
    )

    table_rows: list[str] = []
    for unit in sorted_units:
        div = str(unit.get("division_name") or "")
        team = str(unit.get("org_unit_name") or unit.get("key") or "")
        if unit.get("suppressed"):
            table_rows.append(
                f"<tr><td><strong>{esc(team)}</strong><span class='sub-text'>{esc(div)}</span></td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                "<td>-</td><td class='num'>-</td><td class='num'>-</td><td class='num'>-</td>"
                "<td class='num'>-</td><td class='num'>-</td></tr>"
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
                f'<tr data-team-row="{esc(div + "||" + team)}"><td><strong>{esc(team)}</strong><span class="sub-text">{esc(div)}</span></td>'
                f'<td class="num">{int(unit.get("count") or 0):,}명</td>'
                f"<td>{_org_stacked_bar_html(unit)}</td>"
                f'<td class="num">{esc(format_count_with_share(bc.get("High"), bs.get("High")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Medium"), bs.get("Medium")))}</td>'
                f'<td class="num">{esc(format_count_with_share(bc.get("Low"), bs.get("Low")))}</td>'
                f'<td class="num">{esc(exp_str)}</td>'
                f'<td class="num">{_rate_meter_html(unit.get("expected_exit_rate"), org_rate, max_r)}</td></tr>'
            )

    sup_note = f" 억제 제외 팀 {sup_count}개." if sup_count > 0 else " 전체 팀이 누락 없이 표시됩니다."
    svg_html = _render_funnel_svg(funnel_plot)
    return (
        '<section class="section-block" id="funnel-plot">'
        '<div class="section-head">'
        '<h2 class="section-title">팀별 기대 이직률 관리도 (Spiegelhalter Funnel Plot)</h2>'
        f'<span class="meta-caption">전사 평균 기대 이직률 {org_rate * 100.0:.1f}% 기준</span>'
        "</div>"
        '<div class="legend">'
        '<span class="legend-item"><i class="swatch swatch-accent"></i>전사 평균선</span>'
        '<span class="legend-item"><i class="swatch swatch-med"></i>95% 관리선 (점선)</span>'
        '<span class="legend-item"><i class="swatch swatch-high"></i>99.8% 관리선 (실선 · 평균 대비 1.15배 이상 팀 강조)</span>'
        f"<span>{esc(sup_note.strip())}</span>"
        "</div>"
        f'<div class="svg-wrap">{svg_html}</div>'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>팀 / 본부</th><th class='num'>인원</th><th>위험 구성</th>"
        "<th class='num'>상</th><th class='num'>중</th><th class='num'>하</th>"
        "<th class='num'>기대 이직 인원 (95% 구간)</th><th class='num'>기대 이직률</th>"
        "</tr></thead><tbody>"
        + "".join(table_rows)
        + "</tbody></table></div></section>"
    )


def _render_team_heatmap_section(operational_metrics: Mapping[str, Any] | None) -> str:
    hm = (operational_metrics or {}).get("team_hr_heatmap")
    if not isinstance(hm, Mapping) or not hm.get("available"):
        return ""
    metrics = list(hm.get("metrics") or ())
    teams = list(hm.get("teams") or ())
    baseline = hm.get("org_baseline") or {}
    if not metrics or not teams:
        return ""

    head_cells = ["<th>조직 / 인원</th>"] + [
        f"<th>{esc(ms['label_ko'])}</th>" for ms in metrics
    ]
    rows_html: list[str] = []
    for t in teams:
        div = str(t.get("division_name") or "")
        team = str(t.get("org_unit_name") or "")
        cnt = int(t.get("count") or 0)
        cells = t.get("cells") or {}
        tds: list[str] = [
            f"<td><strong>{esc(team)}</strong><span class='sub-text'>{esc(div)} · {cnt:,}명</span></td>"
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
                b_info = baseline.get(mid) or {}
                b_txt = format_heatmap_metric(b_info.get("mean"), fmt)
                lvl = heatmap_cell_level(pct)
                tip = (
                    f"{team} · {ms['label_ko']}: {val_txt}\n"
                    f"관측 {obs:,}/{cnt:,}명 · 전체 분포 {pct}백분위 (전사 평균 {b_txt})"
                )
                tds.append(
                    f'<td><div class="heatcell" data-heat="{lvl}" tabindex="0" '
                    f'data-tip="{esc(tip)}">{esc(val_txt)}</div></td>'
                )
        rows_html.append("<tr>" + "".join(tds) + "</tr>")

    return (
        '<section class="section-block" id="hr-heatmap">'
        '<div class="section-head">'
        '<h2 class="section-title">조직별 HR 운영 지표 히트맵</h2>'
        '<span class="meta-caption">기준일 이전 확정 기록 기준 · 팀별 기대 이직률 순</span>'
        "</div>"
        f"{render_heatmap_legend_html()}"
        '<div class="table-wrap"><table class="heatmap"><thead><tr>'
        + "".join(head_cells)
        + "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table></div></section>"
    )


def _render_trend_and_survey_section(operational_metrics: Mapping[str, Any] | None) -> str:
    trend = list((operational_metrics or {}).get("monthly_overtime_trend") or ())
    survey = (operational_metrics or {}).get("survey_dimensions")
    has_trend = bool(trend)
    has_survey = isinstance(survey, Mapping) and bool(survey.get("available"))
    if not has_trend and not has_survey:
        return ""

    trend_rows = "".join(
        f"<tr><td>{esc(item.get('month'))}</td>"
        f"<td class='num'>{int(item.get('observed_count') or 0):,}명</td>"
        f"<td class='num'>{float(item.get('mean_overtime_hours') or 0.0):.1f}시간</td>"
        f"<td class='num'>{int(item.get('total_late_count') or 0):,}회</td></tr>"
        for item in trend
    )
    left_html = (
        "<div>"
        '<div class="section-head"><h2 class="section-title">월별 연장근로 추이</h2>'
        '<span class="meta-caption">재직자 기준 · 시간/인</span></div>'
        f'<div class="svg-wrap">{render_monthly_overtime_svg(trend)}</div>'
        '<details class="disclosure"><summary>월별 관측값 보기</summary><div class="disclosure-body">'
        '<div class="table-wrap"><table><thead><tr>'
        "<th>월</th><th class='num'>관측 인원</th><th class='num'>연장근로 평균</th><th class='num'>지각 합계</th>"
        f"</tr></thead><tbody>{trend_rows}</tbody></table></div></div></details>"
        "</div>"
    )
    right_html = (
        "<div>"
        '<div class="section-head"><h2 class="section-title">최근 설문 차원별 응답</h2>'
        '<span class="meta-caption">척도 만점 대비 평균</span></div>'
        f"{render_survey_bars_html(survey)}"
        "</div>"
    )
    return (
        '<section class="section-block" id="operational-trends">'
        f'<div class="grid-2">{left_html}{right_html}</div>'
        "</section>"
    )


def _render_drivers_and_rating_section(
    driver_themes: list[Mapping[str, Any]] | None,
    driver_titles: Mapping[str, str] | None,
    operational_metrics: Mapping[str, Any] | None,
) -> str:
    has_drivers = bool(driver_themes)
    mat = (operational_metrics or {}).get("band_rating_matrix")
    has_mat = isinstance(mat, Mapping) and bool(mat.get("available"))
    if not has_drivers and not has_mat:
        return ""

    titles = driver_titles or {}
    driver_rows: list[str] = []
    for item in driver_themes or ():
        sid = str(item.get("signal_id") or "")
        kind_ko = "개선 가능" if item.get("kind") == "actionable" else "상황 맥락"
        label = titles.get(sid, sid)
        if item.get("suppressed"):
            driver_rows.append(
                f'<div class="metric-bar-row"><span class="metric-bar-label">{esc(label)}</span>'
                f'<span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span><span class="metric-bar-val">-</span></div>'
            )
        else:
            cnt = int(item.get("count") or 0)
            share = float(item.get("share") or 0.0)
            pct = max(0.0, min(100.0, share * 100.0))
            fill_cls = "metric-fill-accent" if item.get("kind") == "actionable" else "metric-fill-med"
            tip = f"{label} ({kind_ko} 요인)\n해당 인원 {cnt:,}명 · 전체 대비 {pct:.1f}%"
            driver_rows.append(
                f'<div class="metric-bar-row metric-bar-row-wide" tabindex="0" data-tip="{esc(tip)}">'
                f'<span class="metric-bar-label" title="{esc(label)}">{esc(label)}'
                f'<span class="sub-text">{esc(kind_ko)}</span></span>'
                f'<div class="metric-track"><i class="{fill_cls}" style="width:{pct:.1f}%"></i></div>'
                f'<span class="metric-bar-val">{cnt:,}명 ({pct:.1f}%)</span>'
                "</div>"
            )

    left_html = (
        '<div id="driver-themes">'
        '<div class="section-head"><h2 class="section-title">조직 전반 주요 위험 요인 분포</h2>'
        '<span class="meta-caption">파란 막대: 개선 가능 · 노란 막대: 상황 맥락</span></div>'
        + ("".join(driver_rows) if driver_rows else '<div class="empty-state">활성화된 주요 위험 요인이 없습니다.</div>')
        + "</div>"
    )

    if not has_mat:
        return f'<section class="section-block">{left_html}</section>'

    cols = list(mat.get("cols") or ())
    rows = list(mat.get("rows") or ())
    counts = mat.get("counts") or {}
    row_totals = mat.get("row_totals") or {}
    col_totals = mat.get("col_totals") or {}

    m_head = "<th>위험 구간 \\ 최근 평가</th>" + "".join(f"<th>{esc(c)}</th>" for c in cols) + "<th>합계</th>"
    m_rows: list[str] = []
    for b in rows:
        b_ko = _BAND_KO.get(b, b)
        b_cls = "chip-high" if b == "High" else ("chip-med" if b == "Medium" else "chip-low")
        tds = [f'<th><span class="chip {b_cls}">{esc(b_ko)}</span></th>']
        for c in cols:
            v = int((counts.get(b) or {}).get(c) or 0)
            hot = b == "High" and c == "4점 이상" and v > 0
            val_cls = "is-risk" if hot else ""
            muted_cls = " zero-muted" if v == 0 else ""
            tds.append(
                f'<td><div class="matrix-cell-static {val_cls}{muted_cls}">'
                f"<strong>{v:,}</strong><small>명</small></div></td>"
            )
        tds.append(f'<td class="num"><strong>{int(row_totals.get(b) or 0):,}명</strong></td>')
        m_rows.append("<tr>" + "".join(tds) + "</tr>")

    foot_tds = ["<th>합계</th>"] + [
        f'<td class="num">{int(col_totals.get(c) or 0):,}명</td>' for c in cols
    ] + [f'<td class="num"><strong>{sum(int(v) for v in row_totals.values()):,}명</strong></td>']

    right_html = (
        '<div id="rating-risk-matrix">'
        '<div class="section-head"><h2 class="section-title">직원 평가 × 퇴사위험 분포</h2>'
        '<span class="meta-caption">고성과자(4점 이상) 중 고위험 인원 확인</span></div>'
        '<div class="table-wrap"><table class="matrix">'
        f"<thead><tr>{m_head}</tr></thead>"
        f"<tbody>{''.join(m_rows)}<tr>{''.join(foot_tds)}</tr></tbody>"
        "</table></div></div>"
    )
    return (
        '<section class="section-block">'
        f'<div class="grid-2">{left_html}{right_html}</div>'
        "</section>"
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
            '<section class="section-block" id="replacement-cost">'
            '<div class="section-head"><h2 class="section-title">대체비용 시나리오</h2></div>'
            f'<p class="section-desc">{esc(horizon_label)}</p>'
            f'<div class="notice-strip">{esc(notice)}</div>'
            "</section>"
        )

    org_rc = replacement_cost.get("org") or {}
    org_base = float(org_rc.get("cost_base_krw") or 0.0)
    sal_cnt = int(replacement_cost.get("salaried_count") or 0)
    scored_cnt = int(replacement_cost.get("scored_count") or 0)

    coverage_html = ""
    if sal_cnt < scored_cnt:
        coverage_html = (
            f'<div class="notice-strip">연봉 보유 기준: '
            f'<strong>연봉 보유 {sal_cnt:,} / {scored_cnt:,}명 기준</strong> '
            f'({esc(replacement_cost.get("coverage_label"))})</div>'
        )

    scenario_cells: list[str] = []
    for spec in replacement_cost.get("scenario_specs") or ():
        pct = int(spec["pct"])
        label = _SCENARIO_KO_LABELS.get(pct, f"{pct}% ({spec.get('citation', '')})")
        amt_str = format_krw_million(org_base * (pct / 100.0))
        scenario_cells.append(
            '<div class="cost-cell">'
            f'<div class="kpi-label">{esc(label)}</div>'
            f'<div class="cost-val">{esc(amt_str)}</div>'
            f'<div class="kpi-sub">출처: {esc(spec.get("citation"))}</div>'
            "</div>"
        )
    default_custom_amt = format_krw_million(org_base * 0.33)
    scenario_cells.append(
        '<div class="cost-cell">'
        '<div class="kpi-label">HR 사용자 입력 배수 (<span id="custom-pct-label">33</span>%)</div>'
        f'<div class="cost-val" id="org-custom-cost">{esc(default_custom_amt)}</div>'
        '<div class="kpi-sub">0–300% 범위 자동 제한 · 100만원 단위 반올림</div>'
        "</div>"
    )

    div_rows: list[str] = []
    for d in replacement_cost.get("divisions") or ():
        dname = str(d.get("division_name") or "")
        if d.get("suppressed"):
            div_rows.append(
                f"<tr><td><strong>{esc(dname)}</strong></td>"
                f'<td class="num"><span class="chip chip-sup">{esc(SUPPRESSED_LABEL_KO)}</span></td>'
                '<td class="num">-</td><td class="num">-</td><td class="num">-</td><td class="num">-</td></tr>'
            )
        else:
            dbase = float(d.get("cost_base_krw") or 0.0)
            dsal = int(d.get("salaried_count") or 0)
            dscored = int(d.get("scored_count") or 0)
            div_rows.append(
                f"<tr><td><strong>{esc(dname)}</strong></td>"
                f'<td class="num">{dsal:,} / {dscored:,}명</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 0.20))}</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 0.33))}</td>'
                f'<td class="num">{esc(format_krw_million(dbase * 1.00))}</td>'
                f'<td class="num rc-div-custom" data-division="{esc(dname)}">{esc(format_krw_million(dbase * 0.33))}</td></tr>'
            )

    return (
        '<section class="section-block" id="replacement-cost">'
        '<div class="section-head">'
        '<h2 class="section-title">대체비용 시나리오 (조직 전체 및 본부 단위)</h2>'
        f'<span class="meta-caption">{esc(horizon_label)}</span>'
        "</div>"
        '<p class="section-desc">미국 연구 출처별 20%·33%·100% 시나리오이며, 팀 및 세부 교차표에서는 제공하지 않습니다.</p>'
        f"{coverage_html}"
        f'<div class="cost-strip">{"".join(scenario_cells)}</div>'
        '<div class="cost-input-row">'
        '<label for="custom-cost-pct"><strong>HR 직접 입력 대체비용 비율 (%):</strong></label>'
        '<input id="custom-cost-pct" type="number" min="0" max="300" step="1" value="33">'
        '<span class="meta-caption" style="margin:0">0~300% 범위 자동 제한 · 1,000,000원 단위 반올림</span>'
        "</div>"
        '<div class="table-wrap"><table><thead><tr>'
        "<th>본부</th><th class='num'>연봉 보유 / 평가 인원</th>"
        "<th class='num'>20% (CAP)</th><th class='num'>33% (Work Inst.)</th>"
        "<th class='num'>100% (Gallup)</th><th class='num'>사용자 입력 (<span id='custom-pct-col'>33</span>%)</th>"
        "</tr></thead><tbody>"
        + "".join(div_rows)
        + "</tbody></table></div></section>"
    )


_ORG_INLINE_JS: str = r"""
(function() {
  var dataEl = document.getElementById("hr-insight-data");
  if (!dataEl) return;
  var DATA = JSON.parse(dataEl.textContent || "{}");
  var SUP_TEXT = "억제됨 (<5명 또는 보완억제)";
  var currentSlice = "division";
  var last2dSlice = "division_x_job_family";
  var zeroViewMode = "compact"; // "compact" (구조적 공백 정리) | "explicit" (전체 0명 셀 노출)

  function makeEl(tag, cls, txt) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (txt !== undefined && txt !== null) el.textContent = String(txt);
    return el;
  }

  function fmtCountShare(c, s) {
    if (c === null || c === undefined || s === null || s === undefined) return "억제됨";
    return Number(c).toLocaleString("ko-KR") + "명 (" + (Number(s) * 100).toFixed(1) + "%)";
  }

  function makeOrgBar(item) {
    if (item.suppressed) return makeEl("span", "chip chip-sup", SUP_TEXT);
    var bc = item.band_counts || {};
    var shares = item.band_shares || {};
    if (bc.High === null && bc.Medium === null && bc.Low === null) {
      return makeEl("span", "chip chip-sup", "일부 구간 억제됨");
    }
    var h = Number(shares.High || 0) * 100;
    var m = Number(shares.Medium || 0) * 100;
    var l = Number(shares.Low || 0) * 100;
    var nTot = Number(item.count || 0);
    var wrap = makeEl("div", "org-bars");
    var segs = [
      ["bar-high", h, "상 " + (bc.High !== null ? bc.High + "명 / " + nTot + "명 (" + h.toFixed(1) + "%)" : "억제됨")],
      ["bar-med", m, "중 " + (bc.Medium !== null ? bc.Medium + "명 / " + nTot + "명 (" + m.toFixed(1) + "%)" : "억제됨")],
      ["bar-low", l, "하 " + (bc.Low !== null ? bc.Low + "명 / " + nTot + "명 (" + l.toFixed(1) + "%)" : "억제됨")]
    ];
    for (var i = 0; i < segs.length; i++) {
      var sp = makeEl("span", segs[i][0]);
      sp.style.width = segs[i][1].toFixed(2) + "%";
      sp.setAttribute("tabindex", "0");
      sp.setAttribute("data-tip", segs[i][2]);
      wrap.appendChild(sp);
    }
    return wrap;
  }

  function makeRateMeter(rate, orgRate, maxScale) {
    var frag = document.createDocumentFragment();
    if (rate === null || rate === undefined) {
      frag.appendChild(document.createTextNode("-"));
      return frag;
    }
    var scale = Math.max(0.15, maxScale, orgRate * 2.0);
    var wPct = Math.max(0, Math.min(100, (Number(rate) / scale) * 100));
    var refPct = Math.max(0, Math.min(100, (Number(orgRate) / scale) * 100));
    var meter = makeEl("span", "rate-meter");
    meter.setAttribute("tabindex", "0");
    meter.setAttribute("data-tip", "기대 이직률 " + (Number(rate) * 100).toFixed(1) + "% (전사 평균 " + (Number(orgRate) * 100).toFixed(1) + "%)");
    var fill = makeEl("i", "rate-meter-fill");
    fill.style.width = wPct.toFixed(1) + "%";
    var ref = makeEl("i", "rate-meter-ref");
    ref.style.left = refPct.toFixed(1) + "%";
    meter.appendChild(fill);
    meter.appendChild(ref);
    frag.appendChild(meter);
    frag.appendChild(document.createTextNode((Number(rate) * 100).toFixed(1) + "%"));
    return frag;
  }

  function isOneToOneMatrix(tbl) {
    var rows = tbl.rows || [];
    var cols = tbl.cols || [];
    if (rows.length === 0 || rows.length !== cols.length) return false;
    var rowNz = {}, colNz = {};
    var cells = tbl.cells || [];
    for (var i = 0; i < cells.length; i++) {
      var c = cells[i];
      if (!c.suppressed && Number(c.count || 0) > 0) {
        rowNz[c.row] = (rowNz[c.row] || 0) + 1;
        colNz[c.col] = (colNz[c.col] || 0) + 1;
      }
    }
    for (var r = 0; r < rows.length; r++) {
      if ((rowNz[rows[r]] || 0) !== 1) return false;
    }
    for (var j = 0; j < cols.length; j++) {
      if ((colNz[cols[j]] || 0) !== 1) return false;
    }
    return true;
  }

  function syncTabActive(sliceKey) {
    var tabBtns = document.querySelectorAll(".tab-btn");
    for (var k = 0; k < tabBtns.length; k++) {
      var isCur = tabBtns[k].getAttribute("data-slice") === sliceKey;
      tabBtns[k].classList.toggle("active", isCur);
      tabBtns[k].setAttribute("aria-selected", isCur ? "true" : "false");
    }
  }

  function syncZeroToggleActive() {
    var segBtns = document.querySelectorAll("[data-zero-mode]");
    for (var j = 0; j < segBtns.length; j++) {
      var isCur = segBtns[j].getAttribute("data-zero-mode") === zeroViewMode;
      segBtns[j].classList.toggle("active", isCur);
      segBtns[j].setAttribute("aria-pressed", isCur ? "true" : "false");
    }
  }

  function renderSlice(sliceKey) {
    currentSlice = sliceKey;
    var s1d = DATA.slices_1d || {};
    var s2d = DATA.slices_2d_division || {};
    if (s2d[sliceKey]) last2dSlice = sliceKey;
    syncTabActive(sliceKey);
    syncZeroToggleActive();

    var container = document.getElementById("slice-display");
    if (!container) return;
    while (container.firstChild) container.removeChild(container.firstChild);

    var orgRate = Number((DATA.funnel_plot && DATA.funnel_plot.org_rate) || 0.0);

    if (s1d[sliceKey]) {
      var rows = s1d[sliceKey].slice();
      var maxR = orgRate * 1.6;
      for (var m = 0; m < rows.length; m++) {
        if (!rows[m].suppressed && rows[m].expected_exit_rate !== null) {
          maxR = Math.max(maxR, Number(rows[m].expected_exit_rate));
        }
      }
      if (sliceKey === "org_unit") {
        rows.sort(function(a, b) {
          return Number(b.expected_exit_rate || 0) - Number(a.expected_exit_rate || 0);
        });
      }
      var table = document.createElement("table");
      var thead = document.createElement("thead");
      var tbody = document.createElement("tbody");
      var hr = document.createElement("tr");
      var headers = sliceKey === "org_unit"
        ? ["팀 / 본부", "인원", "위험 구성", "상 (고위험)", "중 (중위험)", "하 (저위험)", "기대 이직률 (전사 기준선)"]
        : ["구분", "인원", "위험 구성", "상 (고위험)", "중 (중위험)", "하 (저위험)", "기대 이직률 (전사 기준선)"];
      for (var i = 0; i < headers.length; i++) {
        hr.appendChild(makeEl("th", (i === 1 || i >= 3) ? "num" : "", headers[i]));
      }
      thead.appendChild(hr);

      for (var r = 0; r < rows.length; r++) {
        var item = rows[r];
        var tr = document.createElement("tr");
        var tdLabel = document.createElement("td");
        if (sliceKey === "org_unit") {
          tdLabel.appendChild(makeEl("strong", "", item.org_unit_name || item.key || ""));
          tdLabel.appendChild(makeEl("span", "sub-text", item.division_name || ""));
        } else {
          tdLabel.appendChild(makeEl("strong", "", item.key || ""));
        }
        tr.appendChild(tdLabel);

        if (item.suppressed) {
          var tdSup = makeEl("td", "num");
          tdSup.appendChild(makeEl("span", "chip chip-sup", SUP_TEXT));
          tr.appendChild(tdSup);
          tr.appendChild(makeEl("td", "", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
          tr.appendChild(makeEl("td", "num", "-"));
        } else {
          var bc = item.band_counts || {};
          var bs = item.band_shares || {};
          tr.appendChild(makeEl("td", "num", Number(item.count || 0).toLocaleString("ko-KR") + "명"));
          var tdBar = document.createElement("td");
          tdBar.appendChild(makeOrgBar(item));
          tr.appendChild(tdBar);
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.High, bs.High)));
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.Medium, bs.Medium)));
          tr.appendChild(makeEl("td", "num", fmtCountShare(bc.Low, bs.Low)));
          var tdRate = makeEl("td", "num");
          tdRate.appendChild(makeRateMeter(item.expected_exit_rate, orgRate, maxR));
          tr.appendChild(tdRate);
        }
        tbody.appendChild(tr);
      }
      table.appendChild(thead);
      table.appendChild(tbody);
      container.appendChild(table);
    } else if (s2d[sliceKey]) {
      var tbl = s2d[sliceKey];
      var cols = tbl.cols || [];
      var rowNames = tbl.rows || [];
      var byRc = {};
      var cells = tbl.cells || [];
      for (var c = 0; c < cells.length; c++) {
        byRc[cells[c].row + "||" + cells[c].col] = cells[c];
      }

      if (zeroViewMode === "compact" && isOneToOneMatrix(tbl)) {
        var note = makeEl("div", "notice-strip");
        note.appendChild(makeEl("div", "",
          "보기 A (구조적 공백 정리): 현재 데이터에서는 본부와 직군이 1:1로 일치하므로 별도 교차 격자가 '본부' 탭과 동일합니다."
        ));
        var switchBtn = makeEl("button", "btn-quiet", "보기 B로 4×4 전체 격자(0명 셀 포함) 비교하기");
        switchBtn.type = "button";
        switchBtn.style.marginTop = "10px";
        switchBtn.addEventListener("click", function() {
          zeroViewMode = "explicit";
          renderSlice(sliceKey);
        });
        note.appendChild(switchBtn);
        container.appendChild(note);
        return;
      }

      var table2 = document.createElement("table");
      var thead2 = document.createElement("thead");
      var tbody2 = document.createElement("tbody");
      var hr2 = document.createElement("tr");
      hr2.appendChild(makeEl("th", "", "본부 \\ 구분"));
      for (var ci = 0; ci < cols.length; ci++) {
        hr2.appendChild(makeEl("th", "num", cols[ci]));
      }
      thead2.appendChild(hr2);

      for (var ri = 0; ri < rowNames.length; ri++) {
        var rname = rowNames[ri];
        var tr2 = document.createElement("tr");
        var thRow = document.createElement("td");
        thRow.appendChild(makeEl("strong", "", rname));
        tr2.appendChild(thRow);

        for (var cj = 0; cj < cols.length; cj++) {
          var cell = byRc[rname + "||" + cols[cj]];
          var td2 = makeEl("td", "num");
          if (!cell || cell.suppressed) {
            td2.appendChild(makeEl("span", "chip chip-sup", SUP_TEXT));
          } else if (Number(cell.count || 0) === 0) {
            var emptyBox = makeEl("div", zeroViewMode === "compact" ? "cross-cell cross-cell-empty" : "cross-cell zero-muted", zeroViewMode === "compact" ? "–" : "0명");
            td2.appendChild(emptyBox);
          } else {
            var cbc = cell.band_counts || {};
            var rateVal = Number(cell.expected_exit_rate || 0);
            var cls = "cross-cell";
            if (orgRate > 0 && rateVal >= orgRate * 1.25) cls += " cross-cell-hot";
            else if (orgRate > 0 && rateVal >= orgRate * 1.05) cls += " cross-cell-warm";
            var box = makeEl("div", cls);
            box.setAttribute("tabindex", "0");
            var highTxt = cbc.High !== null && cbc.High !== undefined ? ("상 " + cbc.High + " · 중 " + (cbc.Medium || 0) + " · 하 " + (cbc.Low || 0)) : "";
            box.setAttribute("data-tip", rname + " × " + cols[cj] + "\n인원 " + cell.count + "명 · 기대 이직률 " + (rateVal * 100).toFixed(1) + "%" + (highTxt ? "\n" + highTxt : ""));
            box.appendChild(makeEl("strong", "", Number(cell.count).toLocaleString("ko-KR") + "명"));
            var sub = (rateVal * 100).toFixed(1) + "%" + (cbc.High !== null && cbc.High !== undefined ? " · 상 " + cbc.High : "");
            box.appendChild(makeEl("span", "sub-text", sub));
            td2.appendChild(box);
          }
          tr2.appendChild(td2);
        }
        tbody2.appendChild(tr2);
      }
      table2.appendChild(thead2);
      table2.appendChild(tbody2);
      container.appendChild(table2);
    }
  }

  var tabBtns = document.querySelectorAll(".tab-btn");
  for (var b = 0; b < tabBtns.length; b++) {
    tabBtns[b].addEventListener("click", function(ev) {
      renderSlice(ev.currentTarget.getAttribute("data-slice"));
    });
  }

  var segBtns = document.querySelectorAll("[data-zero-mode]");
  for (var s = 0; s < segBtns.length; s++) {
    segBtns[s].addEventListener("click", function(ev) {
      zeroViewMode = ev.currentTarget.getAttribute("data-zero-mode") || "compact";
      var s2d = DATA.slices_2d_division || {};
      var targetSlice = s2d[currentSlice] ? currentSlice : last2dSlice;
      renderSlice(targetSlice);
    });
  }

  // Click a funnel plot team dot -> highlight & scroll to that team's row in the team table
  document.addEventListener("click", function(ev) {
    var dot = ev.target && ev.target.closest ? ev.target.closest("[data-funnel-team]") : null;
    if (!dot) return;
    var key = dot.getAttribute("data-funnel-team");
    var allRows = document.querySelectorAll("[data-team-row]");
    for (var i = 0; i < allRows.length; i++) {
      var match = allRows[i].getAttribute("data-team-row") === key;
      allRows[i].classList.toggle("row-highlight", match);
      if (match) allRows[i].scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });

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
    for (var d = 0; d < divs.length; d++) divMap[divs[d].division_name] = divs[d];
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
    operational_metrics: Mapping[str, Any] | None = None,
) -> str:
    """Render self-contained Korean organization risk infographic dashboard HTML."""
    mode = str(safe_summary.get("mode") or "full")
    if mode == "fallback":
        raise ValueError("Cannot render full org dashboard in fallback mode; use render_fallback_dashboard.")

    suppression_enabled = bool(safe_summary.get("suppression_enabled", False))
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

    suppressed_slices = safe_summary.get("suppressed_slices") or {}
    slices_1d = copy.deepcopy(suppressed_slices.get("slices_1d") or {})
    slices_2d_div = copy.deepcopy(suppressed_slices.get("slices_2d_division") or {})
    funnel_plot = copy.deepcopy(suppressed_slices.get("funnel_plot"))
    driver_themes = copy.deepcopy(safe_summary.get("driver_themes"))

    org_slice = (slices_1d.get("org") or [{}])[0]
    org_rate = float(
        (funnel_plot or {}).get("org_rate")
        or org_slice.get("expected_exit_rate")
        or 0.0
    )
    org_exp_exits = org_slice.get("expected_exits")

    tie_info = dict(band_tie_info or {})
    ties_high = int(tie_info.get("ties_placed_lower_high") or 0)
    ties_med = int(tie_info.get("ties_placed_lower_medium") or 0)
    top_tie_banner = bool(tie_info.get("top_tie_banner"))

    dev_banner_html = ""
    if not_validated:
        dev_banner_html = (
            '<div class="notice-strip notice-warn">'
            "미검증 (--dev): 홀드아웃 검증 결과가 확인되지 않은 개발 모드 실행입니다. 운영 의사결정에 사용할 수 없습니다."
            "</div>"
        )

    top_tie_html = ""
    if top_tie_banner:
        top_tie_html = (
            '<div class="notice-strip notice-warn">'
            "최상위 점수 동점자 비중이 전체의 10%를 초과하여, 해당 최상위 동점자 그룹 전체를 '상' 구간으로 배정했습니다."
            "</div>"
        )

    if contract_ends.get("suppressed"):
        ce_display = SUPPRESSED_LABEL_KO
    else:
        ce_display = f"{int(contract_ends.get('count') or 0):,}명"

    scored_display = SUPPRESSED_LABEL_KO if scored_cnt is None else f"{int(scored_cnt):,}명"
    exp_display = f"{float(org_exp_exits):.1f}명" if org_exp_exits is not None else "-"

    high_share_pct = float(band_shares.get("High") or 0.0) * 100.0
    med_share_pct = float(band_shares.get("Medium") or 0.0) * 100.0
    low_share_pct = float(band_shares.get("Low") or 0.0) * 100.0

    kpi_strip_html = (
        '<div class="kpi-strip" aria-label="핵심 요약 지표">'
        f'<div class="kpi-cell"><div class="kpi-label">평가 대상 재직 인원</div>'
        f'<div class="kpi-value">{esc(scored_display)}</div>'
        f'<div class="kpi-sub">휴직 제외 {on_leave_cnt:,}명 · 계약만료 예정 별도 {esc(ce_display)}</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">고위험 (상 · 상위 10% 기준)</div>'
        f'<div class="kpi-value kpi-value-high">{esc(format_count_with_share(band_counts.get("High"), band_shares.get("High"), suppressed_label=SUPPRESSED_LABEL_KO))}</div>'
        f'<div class="kpi-sub">경계 동점 하향(상→중) {ties_high:,}명</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">중위험 (중 · 차상위 20% 기준)</div>'
        f'<div class="kpi-value kpi-value-med">{esc(format_count_with_share(band_counts.get("Medium"), band_shares.get("Medium"), suppressed_label=SUPPRESSED_LABEL_KO))}</div>'
        f'<div class="kpi-sub">저위험(하) {esc(format_count_with_share(band_counts.get("Low"), band_shares.get("Low"), suppressed_label=SUPPRESSED_LABEL_KO))}</div></div>'
        f'<div class="kpi-cell"><div class="kpi-label">향후 {horizon_days}일 기대 이직 인원</div>'
        f'<div class="kpi-value">{esc(exp_display)}</div>'
        f'<div class="kpi-sub">전사 평균 기대 이직률 {org_rate * 100.0:.1f}% (입력 연간 {esc(rate_pct_str)} 기준)</div></div>'
        "</div>"
        f"{top_tie_html}"
    )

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
            "<p>조직 요약 서술문이 아직 삽입되지 않았습니다. 서술문 검증 및 삽입 단계 실행 후 표시됩니다.</p>"
            "</div>\n"
            f"{NARRATIVE_END_MARKER}"
        )

    hero_row_html = (
        '<section class="section-block no-top">'
        '<div class="grid-2">'
        "<div>"
        '<div class="section-head"><h2 class="section-title">전사 위험 구간 분포</h2>'
        f'<span class="meta-caption">동점자 하향 배치(상→중 {ties_high:,}명 · 중→하 {ties_med:,}명)</span></div>'
        '<div class="prop-stack" aria-label="전사 위험 구간 비율">'
        f'<span class="bar-high" style="width:{high_share_pct:.2f}%" tabindex="0" data-tip="상(고위험) {band_counts.get("High", 0)}명 ({high_share_pct:.1f}%)"></span>'
        f'<span class="bar-med" style="width:{med_share_pct:.2f}%" tabindex="0" data-tip="중(중위험) {band_counts.get("Medium", 0)}명 ({med_share_pct:.1f}%)"></span>'
        f'<span class="bar-low" style="width:{low_share_pct:.2f}%" tabindex="0" data-tip="하(저위험) {band_counts.get("Low", 0)}명 ({low_share_pct:.1f}%)"></span>'
        "</div>"
        '<div class="metric-bar-row"><span class="metric-bar-label"><span class="chip chip-high">상</span> 고위험</span>'
        f'<div class="metric-track"><i class="metric-fill-high" style="width:{high_share_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{esc(format_count_with_share(band_counts.get("High"), band_shares.get("High"), suppressed_label=SUPPRESSED_LABEL_KO))}</span></div>'
        '<div class="metric-bar-row"><span class="metric-bar-label"><span class="chip chip-med">중</span> 중위험</span>'
        f'<div class="metric-track"><i class="metric-fill-med" style="width:{med_share_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{esc(format_count_with_share(band_counts.get("Medium"), band_shares.get("Medium"), suppressed_label=SUPPRESSED_LABEL_KO))}</span></div>'
        '<div class="metric-bar-row"><span class="metric-bar-label"><span class="chip chip-low">하</span> 저위험</span>'
        f'<div class="metric-track"><i class="metric-fill-low" style="width:{low_share_pct:.1f}%"></i></div>'
        f'<span class="metric-bar-val">{esc(format_count_with_share(band_counts.get("Low"), band_shares.get("Low"), suppressed_label=SUPPRESSED_LABEL_KO))}</span></div>'
        "</div>"
        '<div id="org-narrative">'
        '<div class="section-head"><h2 class="section-title">조직 요약 서술</h2>'
        '<span class="meta-caption">수치 일치·금지 표현 자동 검증 통과본</span></div>'
        f"{nar_inner}"
        "</div>"
        "</div></section>"
    )

    tab_buttons: list[str] = []
    for idx, (skey, slabel) in enumerate(_1D_TABS):
        active_cls = " active" if idx == 0 else ""
        tab_buttons.append(
            f'<button type="button" class="tab-btn{active_cls}" data-slice="{esc(skey)}">{esc(slabel)}</button>'
        )
    tab_buttons.append('<span class="tab-divider" aria-hidden="true"></span>')
    for skey, slabel in _2D_TABS:
        tab_buttons.append(
            f'<button type="button" class="tab-btn" data-slice="{esc(skey)}">{esc(slabel)}</button>'
        )

    visibility_note = (
        "엄격 억제 모드: 5명 미만 및 보완 억제 셀이 숨김 처리됩니다."
        if suppression_enabled
        else "HR 내부 전체 노출 모드: 모든 조직·속성 집계가 억제 없이 표시됩니다. 2차원 탭에서는 0명 셀 표시 방식(보기 A/B)을 전환해 비교할 수 있습니다."
    )

    slice_explorer_html = (
        '<section class="section-block" id="slice-explorer">'
        '<div class="section-head">'
        '<h2 class="section-title">조직·속성별 위험 분포 탐색</h2>'
        '<span class="meta-caption">1차원 전체 + 본부 단위 2차원 교차 집계</span>'
        "</div>"
        f'<p class="section-desc">{esc(visibility_note)}</p>'
        '<div class="toolbar-row">'
        f'<div class="tabs">{"".join(tab_buttons)}</div>'
        '<div id="zero-view-toggle" class="seg-group" aria-label="2차원 0명 셀 표시 방식 비교">'
        '<button type="button" class="seg-btn active" data-zero-mode="compact" aria-pressed="true">보기 A · 구조적 공백 정리 (–)</button>'
        '<button type="button" class="seg-btn" data-zero-mode="explicit" aria-pressed="false">보기 B · 전체 0명 셀 노출</button>'
        "</div>"
        "</div>"
        f'{_render_initial_division_table(list(slices_1d.get("division") or []), org_rate)}'
        "</section>"
    )

    # Sanitize replacement_cost strictly to org + 1D divisions ONLY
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

    funnel_html = _render_funnel_and_team_section(funnel_plot, list(slices_1d.get("org_unit") or []))
    heatmap_html = _render_team_heatmap_section(operational_metrics)
    trends_html = _render_trend_and_survey_section(operational_metrics)
    drivers_html = _render_drivers_and_rating_section(driver_themes, driver_titles, operational_metrics)
    rc_html = _render_replacement_cost_section(
        rc_embedded, horizon_days=horizon_days, annual_rate=annual_rate
    )

    header_html = (
        '<header class="topbar">'
        '<div class="topbar-inner">'
        '<div class="title-group">'
        "<h1>HR Insight 조직 인력 유지 위험 대시보드</h1>"
        f'<p class="title-sub">기준일 {esc(as_of_str)} · 향후 {horizon_days}일 · 집계 전용 (개인 식별정보 미포함)</p>'
        "</div>"
        '<div class="topbar-actions">'
        '<span class="scope-pill">HR 부서 내부 전용</span>'
        f"{theme_toggle_button_html()}"
        "</div>"
        "</div>"
        '<div class="meta-bar"><div class="meta-bar-inner">'
        f'<span>입력 연간 이직률 <strong>{esc(rate_pct_str)}</strong></span>'
        f'<span>모델 <strong>{esc(model_version)} ({esc(model_family)})</strong></span>'
        f'<span>검증 상태 <strong>{esc(status_badge)}</strong></span>'
        f'<span>설문 설정 <strong>{esc(survey_note)}</strong></span>'
        f'<span>생성 시각 <strong>{esc(build_time or "-")}</strong></span>'
        "</div></div>"
        "</header>"
    )

    body_html = (
        f"{header_html}\n"
        '<main class="container">\n'
        f'<div class="notice-strip">{esc(USAGE_LIMIT_KO)}</div>\n'
        f"{dev_banner_html}\n"
        f"{kpi_strip_html}\n"
        f"{hero_row_html}\n"
        f"{slice_explorer_html}\n"
        f"{funnel_html}\n"
        f"{heatmap_html}\n"
        f"{trends_html}\n"
        f"{drivers_html}\n"
        f"{rc_html}\n"
        '<footer class="footer-note">'
        "<span>HR Insight · 로컬 전용 정적 HTML · 외부 네트워크 통신 차단</span>"
        f"<span>기준일 {esc(as_of_str)} · 개인 식별정보 미포함</span>"
        "</footer>\n"
        "</main>"
    )

    embedded_data: dict[str, Any] = {
        "mode": mode,
        "suppression_enabled": suppression_enabled,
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
