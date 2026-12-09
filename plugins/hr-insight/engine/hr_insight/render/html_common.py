"""Shared HTML/CSS/JSON escaping, CSP, formula neutralization, and Operate-mode Korean infographic system."""

from __future__ import annotations

import datetime
import html
import json
from typing import Any, Mapping

CSP_POLICY: str = (
    "default-src 'none'; "
    "style-src 'unsafe-inline'; "
    "script-src 'unsafe-inline'; "
    "img-src data:; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'"
)

USAGE_LIMIT_KO: str = (
    "사용 제한 안내: 본 결과는 구성원의 조기 지원·면담·근무환경 개선 목적 전용이며, "
    "징계·인사평가 반영·급여 및 보상 결정·해고/면직·승진 배제 등 어떠한 불이익 조치에도 "
    "사용할 수 없습니다. 모든 최종 판단과 실행 결정은 반드시 담당자(사람)가 직접 검토하여 "
    "내리며, 본 도구는 어떠한 인사 조치도 자동 실행하지 않습니다."
)

SUPPRESSED_LABEL_KO: str = "억제됨 (<5명 또는 보완억제)"

NARRATIVE_START_MARKER: str = "<!-- HR_INSIGHT_NARRATIVE_START -->"
NARRATIVE_END_MARKER: str = "<!-- HR_INSIGHT_NARRATIVE_END -->"


def esc(val: Any) -> str:
    """HTML-escape any value with quote=True; return empty string for None."""
    if val is None:
        return ""
    return html.escape(str(val), quote=True)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (datetime.datetime, datetime.date)):
        return obj.isoformat()
    raise TypeError(f"Unsupported type for embedded JSON: {type(obj).__name__}")


def safe_json_for_script(obj: Any) -> str:
    """Serialize obj to canonical UTF-8 JSON safe for <script type='application/json'>."""
    raw = json.dumps(
        obj,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=_json_default,
    )
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def neutralize_formula_cell(val: Any) -> str:
    """Neutralize spreadsheet formula injection (NFR-6) by prefixing leading triggers with '."""
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def format_pct(share: float | None, digits: int = 1) -> str:
    """Format a proportion in [0, 1] as percentage, or '억제됨' if None."""
    if share is None:
        return "억제됨"
    return f"{float(share) * 100.0:.{digits}f}%"


def format_count_with_share(
    count: int | None,
    share: float | None,
    *,
    suppressed_label: str = "억제됨",
) -> str:
    """Format count beside percentage share, hiding suppressed cells cleanly."""
    if count is None or share is None:
        return suppressed_label
    return f"{int(count):,}명 ({float(share) * 100.0:.1f}%)"


def format_krw_million(raw_krw: float | int | None) -> str:
    """Format KRW amount rounded to 1,000,000 KRW (D32)."""
    if raw_krw is None:
        return "억제됨"
    rounded = int(round(float(raw_krw) / 1_000_000.0) * 1_000_000)
    millions = rounded // 1_000_000
    return f"{rounded:,}원 ({millions:,}백만원)"


def format_narrative_paragraphs(narrative_text: str) -> str:
    """Convert raw narrative text into HTML-escaped paragraphs safe for insertion."""
    blocks = [b.strip() for b in narrative_text.strip().split("\n\n") if b.strip()]
    if not blocks:
        return "<p>요약 내용이 없습니다.</p>"
    paras = []
    for block in blocks:
        lines_html = "<br>".join(esc(line) for line in block.splitlines())
        paras.append(f"<p>{lines_html}</p>")
    return "\n".join(paras)


def theme_toggle_button_html() -> str:
    """Return an accessible SVG-icon button for instant Dark/Light theme switching."""
    return (
        '<button type="button" id="hr-theme-toggle" class="btn btn-quiet" '
        'aria-label="라이트 또는 다크 화면 전환" title="라이트/다크 전환">'
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<circle cx="12" cy="12" r="4"></circle>'
        '<path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41'
        'M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"></path>'
        "</svg>"
        '<span id="hr-theme-label">라이트 모드</span>'
        "</button>"
    )


def render_heatmap_legend_html() -> str:
    return (
        '<div class="legend">'
        "<span>지표별 전체 구성원 분포 기준</span>"
        '<span class="legend-scale">낮은 값<i class="scale-bar" aria-hidden="true"></i>높은 값</span>'
        "<span>셀: 팀 평균 · 색조: 전체 분포 대비 백분위</span>"
        "</div>"
    )


def heatmap_cell_level(percentile: int) -> str:
    """Map 0-100 percentile to discrete CSS data-heat level (accessible in dark & light modes)."""
    p = max(0, min(100, int(percentile)))
    if p <= 20:
        return "1"
    if p <= 40:
        return "2"
    if p <= 60:
        return "3"
    if p <= 80:
        return "4"
    return "5"


def format_heatmap_metric(val: float | None, fmt: str) -> str:
    if val is None:
        return "–"
    f = float(val)
    if fmt == "hours":
        return f"{f:.1f}시간"
    if fmt == "months":
        return f"{f:.1f}개월"
    if fmt == "pct":
        return f"{f * 100.0:.0f}%"
    if fmt == "score5":
        return f"{f:.1f}점"
    return f"{f:.1f}"


def render_monthly_overtime_svg(trend: list[Mapping[str, Any]]) -> str:
    """Render an inline SVG 12-month overtime trend line chart with focusable interactive points."""
    if not trend:
        return '<div class="empty-state">표시할 월별 연장근로 데이터가 없습니다.</div>'

    w, h = 620, 232
    pad_l, pad_r, pad_t, pad_b = 46, 20, 20, 38
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    vals = [float(p.get("mean_overtime_hours") or 0.0) for p in trend]
    max_v = max(vals + [10.0])
    y_top = float(int((max_v * 1.18 + 4.99) // 5) * 5)
    if y_top <= 0:
        y_top = 10.0

    n = len(trend)

    def sx(idx: int) -> float:
        if n <= 1:
            return pad_l + plot_w / 2.0
        return pad_l + (idx / (n - 1)) * plot_w

    def sy(v: float) -> float:
        clamped = max(0.0, min(y_top, v))
        return pad_t + (1.0 - clamped / y_top) * plot_h

    parts: list[str] = [
        f'<svg class="trend-svg" viewBox="0 0 {w} {h}" role="img" aria-label="월별 연장근로 평균 시간 추이">',
        "<title>월별 연장근로 평균 시간 추이</title>",
    ]

    for step in range(3):
        val_tick = y_top * (step / 2.0)
        y_pos = sy(val_tick)
        parts.append(
            f'<line class="gridline" x1="{pad_l}" y1="{y_pos:.1f}" x2="{w - pad_r}" y2="{y_pos:.1f}"/>'
        )
        parts.append(
            f'<text class="axis-tick" x="{pad_l - 8}" y="{y_pos + 4:.1f}" text-anchor="end">{val_tick:.0f}h</text>'
        )

    coords = [(sx(i), sy(vals[i])) for i in range(n)]
    path_d = " ".join(f"{'M' if i == 0 else 'L'}{cx:.1f},{cy:.1f}" for i, (cx, cy) in enumerate(coords))
    area_d = (
        f"M{coords[0][0]:.1f},{sy(0.0):.1f} "
        + " ".join(f"L{cx:.1f},{cy:.1f}" for cx, cy in coords)
        + f" L{coords[-1][0]:.1f},{sy(0.0):.1f} Z"
    )
    parts.append(f'<path class="trend-area" d="{area_d}"/>')
    parts.append(f'<path class="trend-line" d="{path_d}"/>')

    step_label = max(1, n // 6)
    for i, item in enumerate(trend):
        cx, cy = coords[i]
        m_str = str(item.get("month") or "")
        short_m = m_str[2:] if len(m_str) == 7 else m_str
        obs = int(item.get("observed_count") or 0)
        late = int(item.get("total_late_count") or 0)
        tip = f"{m_str} · 평균 {vals[i]:.1f}시간/인\n관측 {obs:,}명 · 지각 합계 {late:,}회"
        parts.append(
            f'<circle class="trend-dot" tabindex="0" cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" '
            f'data-tip="{esc(tip)}" aria-label="{esc(tip)}"/>'
        )
        if i % step_label == 0 or i == n - 1:
            parts.append(
                f'<text class="axis-tick" x="{cx:.1f}" y="{h - 10}" text-anchor="middle">{esc(short_m)}</text>'
            )

    parts.append("</svg>")
    return "".join(parts)


def render_survey_bars_html(survey_dimensions: Mapping[str, Any] | None) -> str:
    """Render latest closed non-health survey dimension horizontal bars."""
    if not survey_dimensions or not survey_dimensions.get("available"):
        return '<div class="empty-state">표시할 최근 종료 설문 데이터가 없습니다.</div>'

    closed_at = str(survey_dimensions.get("closed_at") or "")
    wave_id = str(survey_dimensions.get("wave_id") or "")
    dims = list(survey_dimensions.get("dimensions") or ())
    if not dims:
        return '<div class="empty-state">설문 차원별 응답 데이터가 없습니다.</div>'

    rows: list[str] = [
        f'<p class="meta-caption">최근 종료 설문: <strong>{esc(closed_at)}</strong> ({esc(wave_id)} · 건강·번아웃 문항 제외)</p>'
    ]
    for d in dims:
        lbl = str(d.get("label_ko") or d.get("dimension") or "")
        mean_v = float(d.get("mean") or 0.0)
        smax = max(1, int(d.get("max_scale") or 5))
        resp = int(d.get("respondents") or 0)
        pct = max(0.0, min(100.0, (mean_v / float(smax)) * 100.0))
        tip = f"{lbl} · 평균 {mean_v:.2f} / {smax}\n응답 {resp:,}명"
        rows.append(
            f'<div class="metric-bar-row" tabindex="0" data-tip="{esc(tip)}">'
            f'<span class="metric-bar-label">{esc(lbl)}</span>'
            f'<div class="metric-track"><i class="metric-fill-low" style="width:{pct:.1f}%"></i></div>'
            f'<span class="metric-bar-val">{mean_v:.1f} / {smax}</span>'
            "</div>"
        )
    return "".join(rows)


SHARED_CHROME_JS: str = r"""
(function() {
  var root = document.documentElement;
  var toggleBtn = document.getElementById("hr-theme-toggle");
  var toggleLbl = document.getElementById("hr-theme-label");
  function syncThemeLabel() {
    if (!toggleLbl) return;
    var isLight = root.getAttribute("data-theme") === "light";
    toggleLbl.textContent = isLight ? "다크 모드" : "라이트 모드";
  }
  if (toggleBtn) {
    toggleBtn.addEventListener("click", function() {
      var cur = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      root.setAttribute("data-theme", cur);
      syncThemeLabel();
    });
    syncThemeLabel();
  }

  var tipEl = document.getElementById("hr-tooltip");
  if (!tipEl) return;
  function showTip(target, ev) {
    var txt = target.getAttribute("data-tip");
    if (!txt) return;
    tipEl.textContent = txt;
    tipEl.hidden = false;
    var rect = target.getBoundingClientRect();
    var x = (ev && typeof ev.clientX === "number" && ev.clientX > 0) ? ev.clientX + 14 : rect.left + rect.width / 2;
    var y = (ev && typeof ev.clientY === "number" && ev.clientY > 0) ? ev.clientY + 14 : rect.bottom + 8;
    var tw = tipEl.offsetWidth || 240;
    var th = tipEl.offsetHeight || 52;
    if (x + tw + 12 > window.innerWidth) x = Math.max(12, window.innerWidth - tw - 12);
    if (y + th + 12 > window.innerHeight) y = Math.max(12, rect.top - th - 10);
    tipEl.style.left = x + "px";
    tipEl.style.top = y + "px";
  }
  function hideTip() { tipEl.hidden = true; }

  document.addEventListener("pointerover", function(ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null;
    if (el) showTip(el, ev);
  });
  document.addEventListener("pointermove", function(ev) {
    if (tipEl.hidden) return;
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null;
    if (el) showTip(el, ev);
    else hideTip();
  });
  document.addEventListener("pointerout", function(ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null;
    if (el) hideTip();
  });
  document.addEventListener("focusin", function(ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null;
    if (el) showTip(el, null);
  });
  document.addEventListener("focusout", function(ev) {
    var el = ev.target && ev.target.closest ? ev.target.closest("[data-tip]") : null;
    if (el) hideTip();
  });
})();
""".strip()


SHARED_CSS: str = """
:root,
:root[data-theme="dark"] {
  color-scheme: dark;
  --bg: #111211;
  --surface: #181917;
  --surface-alt: #20211f;
  --surface-hover: #262724;
  --line: #2d2e2b;
  --line-strong: #434440;
  --ink: #f1f0ec;
  --ink-soft: #d2d0c8;
  --muted: #9e9c94;
  --accent: #7aaaf5;
  --accent-ink: #0f172a;
  --accent-soft: rgba(122, 170, 245, 0.14);
  --high: #e87a6b;
  --high-soft: rgba(232, 122, 107, 0.16);
  --high-text: #f39a8e;
  --med: #dfb45b;
  --med-soft: rgba(223, 180, 91, 0.16);
  --med-text: #ecc676;
  --low: #6cb496;
  --low-soft: rgba(108, 180, 150, 0.16);
  --low-text: #88cba9;
  --sup-bg: #242522;
  --sup-text: #9e9c94;
  --warn-bg: rgba(223, 180, 91, 0.12);
  --warn-border: rgba(223, 180, 91, 0.42);
  --warn-text: #f0cf88;
  --heat-1: #213748;
  --heat-2: #2d404b;
  --heat-3: #363834;
  --heat-4: #564932;
  --heat-5: #74582e;
  --heat-ink: #f1f0ec;
  --svg-bg: #151614;
  --svg-grid: #292a27;
  --svg-axis: #5c5d57;
  --shadow: 0 12px 32px rgba(0, 0, 0, 0.45);
}
:root[data-theme="light"] {
  color-scheme: light;
  --bg: #f6f7f9;
  --surface: #ffffff;
  --surface-alt: #f1f4f8;
  --surface-hover: #e8edf4;
  --line: #e2e8f0;
  --line-strong: #cbd5e1;
  --ink: #0f172a;
  --ink-soft: #334155;
  --muted: #526072;
  --accent: #1e40af;
  --accent-ink: #ffffff;
  --accent-soft: #eff6ff;
  --high: #c83e32;
  --high-soft: #fef2f2;
  --high-text: #b42318;
  --med: #b8790a;
  --med-soft: #fffbeb;
  --med-text: #92400e;
  --low: #1e7e5c;
  --low-soft: #ecfdf5;
  --low-text: #065f46;
  --sup-bg: #f1f5f9;
  --sup-text: #526072;
  --warn-bg: #fffbeb;
  --warn-border: #fcd34d;
  --warn-text: #92400e;
  --heat-1: #dbeafe;
  --heat-2: #e0f2fe;
  --heat-3: #f1f5f9;
  --heat-4: #fef3c7;
  --heat-5: #fde68a;
  --heat-ink: #0f172a;
  --svg-bg: #fafbfd;
  --svg-grid: #e2e8f0;
  --svg-axis: #94a3b8;
  --shadow: 0 12px 28px rgba(15, 23, 42, 0.12);
}

*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
::selection { background: var(--accent-soft); color: var(--ink); }
html { scrollbar-color: var(--line-strong) var(--bg); }

body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font: 13.5px/1.6 system-ui, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Pretendard", "Malgun Gothic", sans-serif;
  -webkit-font-smoothing: antialiased;
}

.topbar {
  border-bottom: 1px solid var(--line);
  background: var(--surface);
}
.topbar-inner {
  max-width: 1480px;
  margin: 0 auto;
  padding: 18px 28px;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 14px 20px;
}
.title-group h1 {
  margin: 0;
  font-size: 20px;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: var(--ink);
}
.title-sub {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--muted);
}
.topbar-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.scope-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 5px;
  border: 1px solid var(--line-strong);
  background: var(--surface-alt);
  color: var(--ink-soft);
  font-size: 12px;
  font-weight: 600;
}
.scope-pill-hr {
  border-color: var(--warn-border);
  background: var(--warn-bg);
  color: var(--warn-text);
}

.meta-bar {
  border-top: 1px solid var(--line);
  background: var(--bg);
}
.meta-bar-inner {
  max-width: 1480px;
  margin: 0 auto;
  padding: 9px 28px;
  display: flex;
  flex-wrap: wrap;
  gap: 6px 20px;
  font-size: 12px;
  color: var(--muted);
}
.meta-bar-inner strong {
  color: var(--ink-soft);
  font-weight: 600;
}

.container {
  max-width: 1480px;
  margin: 0 auto;
  padding: 20px 28px 56px;
}

.notice-strip {
  padding: 11px 14px;
  margin-bottom: 18px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  font-size: 12.5px;
  color: var(--ink-soft);
  line-height: 1.55;
}
.notice-warn {
  background: var(--warn-bg);
  border-color: var(--warn-border);
  color: var(--warn-text);
  font-weight: 600;
}

/* 4-column hairline KPI strip (no card-in-card clutter) */
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  margin: 12px 0 28px;
}
.kpi-cell {
  padding: 18px 22px;
}
.kpi-cell:first-child { padding-left: 0; }
.kpi-cell + .kpi-cell { border-left: 1px solid var(--line); }
.kpi-label {
  font-size: 12px;
  color: var(--muted);
  font-weight: 500;
}
.kpi-value {
  margin-top: 6px;
  font-size: 29px;
  line-height: 1.15;
  font-weight: 600;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.kpi-value-high { color: var(--high-text); }
.kpi-value-med { color: var(--med-text); }
.kpi-value-low { color: var(--low-text); }
.kpi-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}

/* Editorial sections */
.section-block {
  padding: 26px 0;
  border-top: 1px solid var(--line);
}
.section-block.no-top {
  border-top: 0;
  padding-top: 4px;
}
.section-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px 16px;
  margin-bottom: 14px;
}
.section-title {
  margin: 0;
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: var(--ink);
}
.section-desc {
  margin: 0 0 14px;
  font-size: 12.5px;
  color: var(--muted);
  max-width: 78ch;
}
.meta-caption {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--muted);
}

.grid-2 {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 32px;
  align-items: start;
}
.grid-2-wide {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 32px;
  align-items: start;
}

/* Controls & buttons */
button, input, select {
  font: inherit;
  color: var(--ink);
  background: var(--surface-alt);
  border: 1px solid var(--line-strong);
  border-radius: 5px;
  min-height: 34px;
  padding: 6px 10px;
  transition: border-color 160ms ease, background-color 160ms ease, color 160ms ease;
}
button {
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
button:hover {
  border-color: var(--accent);
  background: var(--surface-hover);
}
button:focus-visible, input:focus-visible, select:focus-visible, [tabindex="0"]:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.btn-quiet {
  background: var(--surface-alt);
  color: var(--ink-soft);
  font-size: 12px;
  min-height: 30px;
  padding: 4px 10px;
}
.btn-primary {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--accent-ink);
  font-weight: 600;
}
.btn-primary:hover {
  opacity: 0.92;
  background: var(--accent);
}
.row-link {
  border: 0;
  background: none;
  padding: 0;
  min-height: 22px;
  color: var(--accent);
  font-weight: 600;
  text-align: left;
  text-underline-offset: 3px;
}
.row-link:hover {
  background: none;
  text-decoration: underline;
}

/* Tabs & segmented controls */
.toolbar-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px 16px;
  margin-bottom: 14px;
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.tab-btn {
  border: 1px solid var(--line);
  background: transparent;
  color: var(--muted);
  padding: 5px 11px;
  min-height: 32px;
  font-size: 12.5px;
  font-weight: 600;
}
.tab-btn.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--ink);
}
.tab-divider {
  width: 1px;
  height: 20px;
  background: var(--line-strong);
  align-self: center;
  margin: 0 4px;
}
.seg-group {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
}
.seg-btn {
  border: 0;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  min-height: 26px;
  padding: 3px 9px;
  border-radius: 4px;
}
.seg-btn.active {
  background: var(--accent);
  color: var(--accent-ink);
  font-weight: 600;
}

/* Filter bar */
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 12px;
  align-items: end;
  margin-bottom: 10px;
}
.filters label {
  display: grid;
  gap: 4px;
  font-size: 11.5px;
  color: var(--muted);
  font-weight: 500;
}
.filters input { min-width: 185px; }
.filters select { min-width: 140px; }
.scope-counter {
  font-size: 12px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  margin: 4px 0 8px;
}

/* Badges / chips (restrained, semantic only) */
.chip {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 4px;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.chip-high { background: var(--high-soft); color: var(--high-text); }
.chip-med { background: var(--med-soft); color: var(--med-text); }
.chip-low { background: var(--low-soft); color: var(--low-text); }
.chip-sup { background: var(--sup-bg); color: var(--sup-text); border: 1px solid var(--line); }
.chip-info { background: var(--accent-soft); color: var(--accent); }
.chip-caution { background: var(--warn-bg); color: var(--warn-text); border: 1px solid var(--warn-border); }

/* Tables */
.table-wrap {
  overflow-x: auto;
}
.table-scroll {
  max-height: 480px;
  overflow: auto;
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
th, td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--line);
  text-align: left;
  vertical-align: middle;
}
th {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--muted);
  background: var(--surface);
  white-space: nowrap;
}
.table-scroll thead th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: var(--surface);
}
tbody tr:hover { background: var(--surface-hover); }
.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.sub-text {
  display: block;
  font-size: 11.5px;
  color: var(--muted);
  margin-top: 2px;
}
.reason-cell {
  white-space: normal;
  min-width: 240px;
  max-width: 360px;
  font-size: 12.2px;
  color: var(--ink-soft);
  line-height: 1.5;
}
.zero-muted {
  color: var(--muted);
  opacity: 0.65;
}

/* Inline infographic bars & dot plots */
.legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  font-size: 11.5px;
  color: var(--muted);
  margin: 0 0 12px;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.swatch {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 2px;
}
.swatch-high { background: var(--high); }
.swatch-med { background: var(--med); }
.swatch-low { background: var(--low); }
.swatch-accent { background: var(--accent); }
.legend-scale {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.scale-bar {
  display: inline-block;
  width: 88px;
  height: 9px;
  border-radius: 2px;
  background: linear-gradient(90deg, var(--heat-1), var(--heat-3), var(--heat-5));
}

.prop-stack {
  display: flex;
  height: 22px;
  border-radius: 4px;
  overflow: hidden;
  background: var(--surface-alt);
  margin: 10px 0 16px;
}
.prop-stack span { min-width: 0; height: 100%; }
.org-bars {
  display: flex;
  width: 168px;
  height: 10px;
  border-radius: 2px;
  overflow: hidden;
  background: var(--surface-alt);
}
.org-bars span { height: 100%; }
.bar-high { background: var(--high); }
.bar-med { background: var(--med); }
.bar-low { background: var(--low); }

.metric-bar-row {
  display: grid;
  grid-template-columns: 118px minmax(0, 1fr) 88px;
  gap: 12px;
  align-items: center;
  margin: 11px 0;
}
.metric-bar-row-wide {
  grid-template-columns: 220px minmax(0, 1fr) 96px;
}
.metric-bar-label {
  font-size: 12.5px;
  color: var(--ink-soft);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.metric-track {
  height: 8px;
  border-radius: 3px;
  background: var(--surface-alt);
  overflow: hidden;
}
.metric-track i {
  display: block;
  height: 100%;
  border-radius: 3px;
}
.metric-fill-high { background: var(--high); }
.metric-fill-med { background: var(--med); }
.metric-fill-low { background: var(--low); }
.metric-fill-accent { background: var(--accent); }
.metric-bar-val {
  text-align: right;
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  color: var(--ink-soft);
}

.rate-meter {
  position: relative;
  display: inline-block;
  width: 96px;
  height: 7px;
  border-radius: 3px;
  background: var(--surface-alt);
  vertical-align: middle;
  margin-right: 8px;
}
.rate-meter-fill {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  border-radius: 3px;
  background: var(--accent);
}
.rate-meter-ref {
  position: absolute;
  top: -3px;
  bottom: -3px;
  width: 1.5px;
  background: var(--muted);
}
.score-dot {
  display: inline-block;
  width: 64px;
  height: 4px;
  border-radius: 2px;
  background: var(--line-strong);
  position: relative;
  vertical-align: middle;
  margin-right: 8px;
}
.score-dot i {
  position: absolute;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  top: -2px;
  transform: translateX(-50%);
  background: var(--ink-soft);
}

/* Heatmap & 2D matrix */
.heatmap td { padding: 3px 4px; }
.heatmap th { white-space: normal; min-width: 92px; }
.heatmap th:first-child { min-width: 168px; }
.heatcell {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-height: 38px;
  padding: 4px 6px;
  border-radius: 4px;
  border: 1px solid transparent;
  font-size: 12.2px;
  font-variant-numeric: tabular-nums;
  color: var(--heat-ink);
  background: var(--heat-3);
}
.heatcell[data-heat="1"] { background: var(--heat-1); }
.heatcell[data-heat="2"] { background: var(--heat-2); }
.heatcell[data-heat="3"] { background: var(--heat-3); }
.heatcell[data-heat="4"] { background: var(--heat-4); }
.heatcell[data-heat="5"] { background: var(--heat-5); }
.heatcell:hover, .heatcell:focus-visible { border-color: var(--accent); }

.matrix th, .matrix td {
  text-align: center;
  vertical-align: middle;
}
.matrix-cell-btn {
  width: 100%;
  min-height: 46px;
  border: 1px solid transparent;
  background: var(--surface-alt);
  border-radius: 4px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  font-variant-numeric: tabular-nums;
}
.matrix-cell-btn strong {
  font-size: 17px;
  font-weight: 600;
  line-height: 1.1;
}
.matrix-cell-btn small {
  font-size: 10.5px;
  color: var(--muted);
}
.matrix-cell-btn.is-risk strong { color: var(--high-text); }
.matrix-cell-btn.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}
.matrix-cell-static {
  width: 100%;
  min-height: 46px;
  border-radius: 4px;
  background: var(--surface-alt);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  font-variant-numeric: tabular-nums;
}
.matrix-cell-static strong {
  font-size: 17px;
  font-weight: 600;
  line-height: 1.1;
}
.matrix-cell-static small {
  font-size: 10.5px;
  color: var(--muted);
}
.matrix-cell-static.is-risk strong { color: var(--high-text); }
.row-highlight {
  background: var(--accent-soft) !important;
  outline: 1px solid var(--accent);
}
.filter-status-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
  border: 1px solid var(--accent);
  border-radius: 6px;
  background: var(--accent-soft);
  font-size: 12.5px;
  color: var(--ink);
}
.row-link.active {
  color: var(--ink);
  text-decoration: underline;
  font-weight: 700;
}

.cross-cell {
  border-radius: 4px;
  padding: 7px 8px;
  min-width: 104px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  background: var(--surface-alt);
}
.cross-cell-empty {
  background: transparent;
  color: var(--muted);
  text-align: center;
}
.cross-cell-hot { background: var(--high-soft); }
.cross-cell-warm { background: var(--med-soft); }

/* SVG charts */
.svg-wrap {
  width: 100%;
  overflow-x: auto;
  margin-bottom: 14px;
}
svg.funnel-svg, svg.trend-svg {
  width: 100%;
  height: auto;
  display: block;
  background: var(--svg-bg);
  border: 1px solid var(--line);
  border-radius: 6px;
}
svg.funnel-svg { max-width: 820px; }
svg .gridline { stroke: var(--svg-grid); stroke-width: 1; }
svg .axis-line { stroke: var(--svg-axis); stroke-width: 1.2; }
svg .axis-tick { fill: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
svg .trend-line { fill: none; stroke: var(--accent); stroke-width: 2.2; }
svg .trend-area { fill: var(--accent-soft); }
svg .trend-dot { fill: var(--accent); stroke: var(--svg-bg); stroke-width: 1.5; cursor: pointer; }
svg .funnel-dot { fill: var(--accent); stroke: var(--svg-bg); stroke-width: 1.4; cursor: pointer; }
svg .funnel-dot-high { fill: var(--high); }
svg .funnel-label { fill: var(--ink-soft); font-size: 10.5px; }

/* Narrative editorial prose */
.narrative-box {
  max-width: 70ch;
  font-size: 13.5px;
  line-height: 1.72;
  color: var(--ink-soft);
}
.narrative-box p { margin: 0 0 11px; }
.narrative-box p:last-child { margin-bottom: 0; }

/* Replacement cost strip */
.cost-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  border-top: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
  margin: 12px 0 16px;
}
.cost-cell {
  padding: 14px 18px;
}
.cost-cell:first-child { padding-left: 0; }
.cost-cell + .cost-cell { border-left: 1px solid var(--line); }
.cost-val {
  margin-top: 5px;
  font-size: 19px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.cost-input-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
  font-size: 12.5px;
}
.cost-input-row input[type="number"] {
  width: 88px;
  font-weight: 600;
  text-align: right;
  font-variant-numeric: tabular-nums;
}

/* Details accordion */
details.disclosure {
  border-top: 1px solid var(--line);
  padding: 14px 0;
}
details.disclosure summary {
  cursor: pointer;
  font-weight: 600;
  font-size: 14px;
  color: var(--ink);
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
}
details.disclosure summary::after {
  content: "+";
  font-size: 16px;
  color: var(--muted);
  font-weight: 400;
}
details.disclosure[open] summary::after { content: "−"; }
details.disclosure > .disclosure-body { margin-top: 14px; }

/* Floating tooltip & native dialog drawer */
.chart-tooltip {
  position: fixed;
  z-index: 50;
  padding: 8px 11px;
  border: 1px solid var(--line-strong);
  border-radius: 6px;
  background: var(--surface);
  color: var(--ink);
  box-shadow: var(--shadow);
  max-width: 310px;
  pointer-events: none;
  white-space: pre-line;
  font-size: 12px;
  line-height: 1.5;
}
dialog.detail-drawer {
  background: var(--surface);
  color: var(--ink);
  border: 1px solid var(--line-strong);
  border-radius: 8px;
  width: min(760px, 94vw);
  max-height: 86vh;
  overflow: auto;
  padding: 24px 26px;
  box-shadow: var(--shadow);
}
dialog.detail-drawer::backdrop {
  background: rgba(0, 0, 0, 0.62);
}
.drawer-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--line);
  margin-bottom: 16px;
}
.drawer-driver {
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
}
.drawer-action {
  margin-top: 6px;
  font-size: 12.5px;
  color: var(--accent);
}
.drawer-kv-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));
  gap: 10px 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
  margin-bottom: 14px;
}
.drawer-kv-label { font-size: 11px; color: var(--muted); }
.drawer-kv-val { font-size: 14px; font-weight: 600; font-variant-numeric: tabular-nums; }

.empty-state {
  padding: 28px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 13px;
  border: 1px dashed var(--line-strong);
  border-radius: 6px;
}
.footer-note {
  margin-top: 32px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  font-size: 12px;
  color: var(--muted);
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
}

@media (max-width: 960px) {
  .kpi-strip, .cost-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .kpi-cell:nth-child(3), .cost-cell:nth-child(3) { border-left: 0; padding-left: 0; border-top: 1px solid var(--line); }
  .kpi-cell:nth-child(4), .cost-cell:nth-child(4) { border-top: 1px solid var(--line); }
  .grid-2, .grid-2-wide { grid-template-columns: 1fr; gap: 24px; }
}
@media (max-width: 640px) {
  .topbar-inner, .meta-bar-inner, .container { padding-left: 16px; padding-right: 16px; }
  .kpi-value { font-size: 24px; }
}
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; animation: none !important; }
}
@media print {
  :root, :root[data-theme="dark"] {
    color-scheme: light;
    --bg: #ffffff;
    --surface: #ffffff;
    --surface-alt: #f8fafc;
    --line: #cbd5e1;
    --ink: #0f172a;
    --ink-soft: #334155;
    --muted: #475569;
    --svg-bg: #ffffff;
  }
  .topbar-actions, .tabs, .seg-group, .filters, .btn-quiet, #hr-tooltip { display: none !important; }
  .table-scroll { max-height: none; overflow: visible; }
}
""".strip()


def render_html_document(
    *,
    title: str,
    body_html: str,
    embedded_data: Mapping[str, Any] | None = None,
    extra_css: str = "",
    inline_js: str = "",
) -> str:
    """Wrap body HTML in a hardened, self-contained HTML5 document with strict CSP."""
    data_tag = ""
    if embedded_data is not None:
        json_str = safe_json_for_script(embedded_data)
        data_tag = f'\n<script type="application/json" id="hr-insight-data">{json_str}</script>'

    combined_js = "\n".join(s for s in (SHARED_CHROME_JS, inline_js.strip()) if s)
    script_tag = f"\n<script>\n{combined_js}\n</script>" if combined_js else ""

    return (
        "<!DOCTYPE html>\n"
        '<html lang="ko" data-theme="dark">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{CSP_POLICY}">\n'
        f"<title>{esc(title)}</title>\n"
        "<style>\n"
        f"{SHARED_CSS}\n"
        f"{extra_css}"
        "</style>\n"
        "</head>\n"
        "<body>\n"
        f"{body_html}\n"
        '<div id="hr-tooltip" class="chart-tooltip" role="tooltip" hidden></div>'
        f"{data_tag}"
        f"{script_tag}\n"
        "</body>\n"
        "</html>\n"
    )
