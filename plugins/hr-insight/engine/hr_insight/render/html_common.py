"""Shared HTML/CSS/JSON escaping, CSP, formula neutralization, and Korean infographic helpers."""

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
    """Format count beside percentage share (FR-33/FR-36), hiding suppressed cells cleanly."""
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


SHARED_CSS: str = """
:root {
  --bg: #f4f6f9;
  --surface: #ffffff;
  --surface-alt: #f8fafc;
  --border: #e2e8f0;
  --text: #0f172a;
  --muted: #475569;
  --accent: #1d4ed8;
  --accent-soft: #eff6ff;
  --high-bg: #fef2f2;
  --high-text: #b91c1c;
  --high-border: #fecaca;
  --high-bar: #dc2626;
  --med-bg: #fffbeb;
  --med-text: #b45309;
  --med-border: #fde68a;
  --med-bar: #d97706;
  --low-bg: #ecfdf5;
  --low-text: #047857;
  --low-border: #a7f3d0;
  --low-bar: #059669;
  --sup-bg: #f1f5f9;
  --sup-text: #475569;
  --sup-border: #cbd5e1;
  --warn-bg: #fff7ed;
  --warn-text: #9a3412;
  --warn-border: #fdba74;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px 16px 48px;
  font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.55;
  font-size: 14px;
}
.container {
  max-width: 1180px;
  margin: 0 auto;
}
.header-card {
  background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
  color: #ffffff;
  border-radius: 14px;
  padding: 24px 28px;
  margin-bottom: 18px;
  box-shadow: 0 4px 16px rgba(15, 23, 42, 0.08);
}
.header-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.header-title {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
}
.header-subtitle {
  margin: 4px 0 0;
  font-size: 13px;
  color: #cbd5e1;
}
.scope-pill {
  display: inline-block;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  border: 1px solid rgba(255, 255, 255, 0.32);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}
.meta-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 20px;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.18);
  font-size: 12.5px;
  color: #e2e8f0;
}
.meta-item strong {
  color: #ffffff;
  font-weight: 600;
}
.banner {
  border-radius: 10px;
  padding: 13px 16px;
  margin-bottom: 16px;
  border: 1px solid var(--border);
  font-size: 13px;
}
.banner-limit {
  background: #eff6ff;
  border-color: #bfdbfe;
  color: #1e3a8a;
}
.banner-warn {
  background: var(--warn-bg);
  border-color: var(--warn-border);
  color: var(--warn-text);
  font-weight: 600;
}
.banner-fallback {
  background: #f8fafc;
  border-color: #94a3b8;
  color: #1e293b;
  font-weight: 600;
}
.section-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px 22px;
  margin-bottom: 18px;
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
}
.section-title {
  margin: 0 0 6px;
  font-size: 16px;
  font-weight: 700;
  color: var(--text);
}
.section-desc {
  margin: 0 0 14px;
  font-size: 12.5px;
  color: var(--muted);
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}
.kpi-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.kpi-label {
  font-size: 12px;
  color: var(--muted);
  font-weight: 600;
  margin-bottom: 6px;
}
.kpi-value {
  font-size: 20px;
  font-weight: 700;
  color: var(--text);
}
.kpi-sub {
  margin-top: 4px;
  font-size: 12px;
  color: var(--muted);
}
.chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
  border: 1px solid transparent;
  white-space: nowrap;
}
.chip-high { background: var(--high-bg); color: var(--high-text); border-color: var(--high-border); }
.chip-med { background: var(--med-bg); color: var(--med-text); border-color: var(--med-border); }
.chip-low { background: var(--low-bg); color: var(--low-text); border-color: var(--low-border); }
.chip-sup { background: var(--sup-bg); color: var(--sup-text); border-color: var(--sup-border); }
.chip-info { background: var(--accent-soft); color: var(--accent); border-color: #bfdbfe; }
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 14px;
}
.tab-btn {
  appearance: none;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  color: var(--muted);
  padding: 7px 12px;
  border-radius: 8px;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}
.tab-btn.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #ffffff;
}
.table-wrap {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
th, td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  vertical-align: middle;
}
th {
  background: var(--surface-alt);
  color: var(--muted);
  font-weight: 700;
  font-size: 12px;
  white-space: nowrap;
}
.num { text-align: right; font-variant-numeric: tabular-nums; }
.stacked-bar {
  display: flex;
  height: 12px;
  width: 100%;
  min-width: 110px;
  background: #e2e8f0;
  border-radius: 999px;
  overflow: hidden;
}
.bar-high { background: var(--high-bar); }
.bar-med { background: var(--med-bar); }
.bar-low { background: var(--low-bar); }
.theme-bar-track {
  width: 100%;
  min-width: 120px;
  height: 10px;
  background: #e2e8f0;
  border-radius: 999px;
  overflow: hidden;
}
.theme-bar-fill {
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
}
.cost-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}
.cost-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.cost-input-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin: 12px 0 16px;
  padding: 12px 14px;
  background: var(--accent-soft);
  border: 1px solid #bfdbfe;
  border-radius: 10px;
}
.cost-input-row input[type="number"] {
  width: 96px;
  padding: 6px 8px;
  border: 1px solid #93c5fd;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 700;
}
.narrative-box {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
}
.svg-wrap {
  width: 100%;
  overflow-x: auto;
  margin-bottom: 14px;
}
svg.funnel-svg {
  width: 100%;
  max-width: 760px;
  height: auto;
  display: block;
  margin: 0 auto;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 10px;
}
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}
.filter-bar select, .filter-bar input {
  padding: 7px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 13px;
  background: #ffffff;
}
.person-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 12px;
  background: var(--surface);
}
.person-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 10px;
}
.driver-list {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 10px;
}
.driver-box {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px;
}
.action-box {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--border);
  font-size: 12.5px;
  color: #1e3a8a;
}
.footer-note {
  margin-top: 20px;
  font-size: 12px;
  color: var(--muted);
  text-align: center;
}
@media print {
  body { background: #ffffff; padding: 0; }
  .section-card, .header-card { box-shadow: none; break-inside: avoid; }
  .tabs, .filter-bar { display: none; }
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
    script_tag = ""
    if inline_js.strip():
        script_tag = f"\n<script>\n{inline_js.strip()}\n</script>"

    return (
        "<!DOCTYPE html>\n"
        '<html lang="ko">\n'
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
        f"{body_html}"
        f"{data_tag}"
        f"{script_tag}\n"
        "</body>\n"
        "</html>\n"
    )
