"""Canonical safe_summary.json builder (FR-44, D3, D32 commit 489cf8b)."""

from __future__ import annotations

import copy
import datetime
from typing import Any, Mapping

from hr_insight.model import ModelGateState
from hr_insight.quality import QualityResult

_FORBIDDEN_SUMMARY_KEYS: frozenset[str] = frozenset(
    {
        "replacement_cost",
        "cost_base_krw",
        "employee_records",
        "employee_id",
        "employee_ids",
        "identifiers_by_id",
        "name",
        "names",
        "hr_employee_context",
    }
)


def _assert_no_forbidden_keys(obj: Any, path: str = "") -> None:
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            k_str = str(key)
            if k_str in _FORBIDDEN_SUMMARY_KEYS:
                raise ValueError(
                    f"Forbidden key {k_str!r} detected in safe summary at {path or 'root'}"
                )
            _assert_no_forbidden_keys(val, f"{path}.{k_str}" if path else k_str)
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_no_forbidden_keys(item, f"{path}[{idx}]")


def _build_schema_counts(inspect_report: Mapping[str, Any]) -> dict[str, Any]:
    sheets = inspect_report.get("sheets") or []
    hidden_sheets = inspect_report.get("hidden_sheets") or []
    comment_counts = inspect_report.get("comment_counts") or {}
    sheet_summaries = [
        {
            "sheet": str(s.get("name") or ""),
            "column_count": len(s.get("columns") or ()),
            "row_count": int(s.get("row_count") or 0),
        }
        for s in sheets
    ]
    return {
        "sheet_count": len(sheet_summaries),
        "total_columns": sum(s["column_count"] for s in sheet_summaries),
        "total_rows": sum(s["row_count"] for s in sheet_summaries),
        "sheets": sheet_summaries,
        "hidden_sheet_count": len(hidden_sheets),
        "hidden_sheets": [
            {"sheet": str(h.get("name") or ""), "state": str(h.get("state") or "")}
            for h in hidden_sheets
        ],
        "comment_counts": {str(k): int(v) for k, v in comment_counts.items()},
        "total_comments": int(inspect_report.get("total_comments") or 0),
    }


def build_safe_summary(
    *,
    inspect_report: Mapping[str, Any],
    quality_result: QualityResult,
    aggregates: Mapping[str, Any],
    fairness_report: Mapping[str, Any] | None,
    gate_state: ModelGateState,
    as_of: datetime.date,
    annual_rate: float | None,
    excluded_objector_count: int,
) -> dict[str, Any]:
    """Assemble JSON-safe, aggregate-only summary for LLM consumption (FR-44, no replacement_cost)."""
    is_fallback = gate_state.mode == "fallback" or bool(aggregates.get("fallback_mode"))
    active_or_model_spec = gate_state.active_spec or gate_state.model_spec or {}
    model_family = active_or_model_spec.get("family")

    slices_1d = copy.deepcopy(aggregates.get("slices_1d") or {})
    slices_2d_div = copy.deepcopy(aggregates.get("slices_2d_division") or {})

    org_slice_list = slices_1d.get("org") or []
    org_slice = org_slice_list[0] if org_slice_list else {}

    key_counts: dict[str, Any] = {
        "scored": 0 if is_fallback else aggregates.get("active_count"),
        "active_employees": aggregates.get("active_count"),
        "on_leave": int(quality_result.on_leave_count),
        "contract_ends": copy.deepcopy(aggregates.get("contract_ends_within_horizon")),
    }
    if not is_fallback:
        key_counts["band_counts"] = copy.deepcopy(org_slice.get("band_counts"))
        key_counts["band_shares"] = copy.deepcopy(org_slice.get("band_shares"))

    suppressed_slices: dict[str, Any] = {
        "slices_1d": slices_1d,
        "slices_2d_division": slices_2d_div,
    }
    if not is_fallback and aggregates.get("funnel_plot") is not None:
        suppressed_slices["funnel_plot"] = copy.deepcopy(aggregates["funnel_plot"])

    summary: dict[str, Any] = {
        "as_of_date": as_of.isoformat(),
        "mode": gate_state.mode,
        "suppression_enabled": bool(aggregates.get("suppression_enabled", False)),
        "model_version": gate_state.model_version,
        "model_family": model_family,
        "horizon_days": int(gate_state.horizon_days),
        "holdout_status": gate_state.holdout_status,
        "survey_variant_active": bool(gate_state.survey_variant_active),
        "not_validated_banner": bool(gate_state.not_validated_banner),
        "annual_rate": float(annual_rate) if annual_rate is not None else None,
        "notices": list(gate_state.notices),
        "schema_counts": _build_schema_counts(inspect_report),
        "quality_counts": copy.deepcopy(quality_result.report),
        "excluded_objector_count": int(excluded_objector_count),
        "key_counts": key_counts,
        "suppressed_slices": suppressed_slices,
        "driver_themes": None if is_fallback else copy.deepcopy(aggregates.get("driver_themes")),
        "fallback_metrics": copy.deepcopy(aggregates.get("fallback_metrics")) if is_fallback else None,
        "fairness_audit": None if is_fallback else copy.deepcopy(fairness_report),
    }

    _assert_no_forbidden_keys(summary)
    return summary
