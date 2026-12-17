"""HTML dashboard renderers for organization, HR-only local, and fallback views."""

from __future__ import annotations

from hr_insight.render.fallback_dashboard import render_fallback_dashboard
from hr_insight.render.hr_dashboard import build_hr_payload, render_hr_dashboard
from hr_insight.render.html_common import (
    CSP_POLICY,
    NARRATIVE_END_MARKER,
    NARRATIVE_START_MARKER,
    SUPPRESSED_LABEL_KO,
    USAGE_LIMIT_KO,
    esc,
    neutralize_formula_cell,
    safe_json_for_script,
)
from hr_insight.render.org_dashboard import render_org_dashboard, render_org_with_narrative

__all__ = [
    "CSP_POLICY",
    "NARRATIVE_END_MARKER",
    "NARRATIVE_START_MARKER",
    "SUPPRESSED_LABEL_KO",
    "USAGE_LIMIT_KO",
    "build_hr_payload",
    "esc",
    "neutralize_formula_cell",
    "render_fallback_dashboard",
    "render_hr_dashboard",
    "render_org_dashboard",
    "render_org_with_narrative",
    "safe_json_for_script",
]
