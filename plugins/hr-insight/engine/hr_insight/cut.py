"""As-of cut-off filtering and post-cut leakage assertions (FR-6, FR-7, FR-41)."""

from __future__ import annotations

import copy
import datetime
from dataclasses import dataclass, field
from typing import Any

from hr_insight.load import LoadedWorkbook

_FINAL_REVIEW_STATUSES: frozenset[str] = frozenset({"확정", "final", "finalized"})


class AsOfMismatchError(ValueError):
    """Raised when the workbook snapshot's as_of column mismatches the user's as_of (exit 2)."""


class AsOfAssertionError(RuntimeError):
    """Raised when any post-cut row violates the as-of cut invariants (exit 4)."""


@dataclass
class CutResult:
    """As-of filtered feature and audit tables plus dropped row counts."""

    tables: dict[str, list[dict[str, Any]]]
    audit_tables: dict[str, list[dict[str, Any]]]
    dropped_counts: dict[str, int]
    as_of: datetime.date
    survey_identified: bool = False
    column_classes: dict[str, dict[str, str]] = field(default_factory=dict)


def _normalize_as_of(as_of: datetime.date) -> datetime.date:
    if isinstance(as_of, datetime.datetime):
        return as_of.date()
    if isinstance(as_of, datetime.date):
        return as_of
    raise AsOfMismatchError(f"Expected datetime.date for as_of, got {type(as_of).__name__}")


def _is_final_review_status(status: Any) -> bool:
    if status is None:
        return False
    return str(status).strip().lower() in _FINAL_REVIEW_STATUSES


def _filter_attendance(
    rows: list[dict[str, Any]], as_of_month: str
) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in rows:
        pm = row.get("pay_month")
        if pm is not None and pm <= as_of_month:
            kept.append(dict(row))
        else:
            dropped += 1
    return kept, dropped


def _filter_leave(
    rows: list[dict[str, Any]], as_of: datetime.date
) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in rows:
        req_at = row.get("requested_at")
        start_dt = row.get("start_date")
        if (
            req_at is not None
            and start_dt is not None
            and req_at <= as_of
            and start_dt <= as_of
        ):
            kept.append(dict(row))
        else:
            dropped += 1
    return kept, dropped


def _filter_compensation(
    rows: list[dict[str, Any]], as_of: datetime.date
) -> tuple[list[dict[str, Any]], int]:
    kept: list[dict[str, Any]] = []
    dropped = 0
    for row in rows:
        eff_from = row.get("effective_from")
        rec_at = row.get("recorded_at")
        if eff_from is not None and eff_from <= as_of and (rec_at is None or rec_at <= as_of):
            row_copy = dict(row)
            eff_to = row_copy.get("effective_to")
            if eff_to is not None and eff_to > as_of:
                row_copy["effective_to"] = None
            kept.append(row_copy)
        else:
            dropped += 1
    return kept, dropped


def assert_as_of_cut(tables: dict[str, list[dict[str, Any]]], as_of: datetime.date) -> None:
    """Assert that zero kept rows violate as-of cut rules (excluding declared future-known fields)."""
    cutoff = _normalize_as_of(as_of)
    as_of_month = cutoff.strftime("%Y-%m")

    for row in tables.get("employees_current", []):
        row_as_of = row.get("as_of")
        if row_as_of is not None and row_as_of != cutoff:
            raise AsOfAssertionError(
                f"employees_current row has as_of={row_as_of!r} != {cutoff!r}"
            )

    for tbl_name in ("attendance_monthly", "attendance_sick_days"):
        for row in tables.get(tbl_name, []):
            pm = row.get("pay_month")
            if pm is None or pm > as_of_month:
                raise AsOfAssertionError(
                    f"{tbl_name} row violates as-of month {as_of_month}: pay_month={pm!r}"
                )

    for row in tables.get("performance_reviews", []):
        status = row.get("status")
        fin_at = row.get("finalized_at")
        if not _is_final_review_status(status) or fin_at is None or fin_at > cutoff:
            raise AsOfAssertionError(
                f"performance_reviews row violates as-of cut: status={status!r}, finalized_at={fin_at!r}"
            )

    for row in tables.get("personnel_actions", []):
        eff = row.get("effective_date")
        if eff is None or eff > cutoff:
            raise AsOfAssertionError(
                f"personnel_actions row violates as-of cut: effective_date={eff!r}"
            )

    for row in tables.get("promotion_reviews", []):
        dec = row.get("decided_at")
        if dec is None or dec > cutoff:
            raise AsOfAssertionError(
                f"promotion_reviews row violates as-of cut: decided_at={dec!r}"
            )

    for row in tables.get("compensation", []):
        eff_from = row.get("effective_from")
        rec_at = row.get("recorded_at")
        eff_to = row.get("effective_to")
        if eff_from is None or eff_from > cutoff:
            raise AsOfAssertionError(
                f"compensation row violates as-of cut: effective_from={eff_from!r}"
            )
        if rec_at is not None and rec_at > cutoff:
            raise AsOfAssertionError(
                f"compensation row violates as-of cut: recorded_at={rec_at!r}"
            )
        if eff_to is not None and eff_to > cutoff:
            raise AsOfAssertionError(
                f"compensation row has unclosed future effective_to={eff_to!r}"
            )

    for row in tables.get("oncall_shifts", []):
        wk = row.get("week_start")
        if wk is None or wk > cutoff:
            raise AsOfAssertionError(
                f"oncall_shifts row violates as-of cut: week_start={wk!r}"
            )

    for tbl_name in ("leave_requests", "health_leave_requests"):
        for row in tables.get(tbl_name, []):
            req_at = row.get("requested_at")
            start_dt = row.get("start_date")
            if req_at is None or req_at > cutoff or start_dt is None or start_dt > cutoff:
                raise AsOfAssertionError(
                    f"{tbl_name} row violates as-of cut: requested_at={req_at!r}, start_date={start_dt!r}"
                )

    for row in tables.get("training_enrollments", []):
        comp_at = row.get("completed_at")
        if comp_at is None or comp_at > cutoff:
            raise AsOfAssertionError(
                f"training_enrollments row violates as-of cut: completed_at={comp_at!r}"
            )

    if "surveys" in tables:
        valid_survey_ids: set[Any] = set()
        for row in tables["surveys"]:
            closed_at = row.get("closed_at")
            if closed_at is None or closed_at > cutoff:
                raise AsOfAssertionError(
                    f"surveys row violates as-of cut: closed_at={closed_at!r}"
                )
            sid = row.get("survey_id")
            if sid is not None:
                valid_survey_ids.add(sid)

        for row in tables.get("survey_questions", []):
            if row.get("survey_id") not in valid_survey_ids:
                raise AsOfAssertionError(
                    f"survey_questions row references unkept survey_id={row.get('survey_id')!r}"
                )

        for row in tables.get("survey_responses", []):
            if row.get("survey_id") not in valid_survey_ids:
                raise AsOfAssertionError(
                    f"survey_responses row references unkept survey_id={row.get('survey_id')!r}"
                )

        if "survey_answers" in tables:
            has_resp = "survey_responses" in tables
            has_ques = "survey_questions" in tables
            valid_resp_ids = (
                {r.get("response_id") for r in tables["survey_responses"] if r.get("response_id") is not None}
                if has_resp
                else set()
            )
            valid_ques_ids = (
                {r.get("question_id") for r in tables["survey_questions"] if r.get("question_id") is not None}
                if has_ques
                else set()
            )
            for row in tables["survey_answers"]:
                if not valid_survey_ids:
                    raise AsOfAssertionError("survey_answers present with zero kept surveys")
                if has_resp and row.get("response_id") not in valid_resp_ids:
                    raise AsOfAssertionError(
                        f"survey_answers row references unkept response_id={row.get('response_id')!r}"
                    )
                if has_ques and row.get("question_id") not in valid_ques_ids:
                    raise AsOfAssertionError(
                        f"survey_answers row references unkept question_id={row.get('question_id')!r}"
                    )
    else:
        for tbl_name in ("survey_questions", "survey_responses", "survey_answers"):
            if tables.get(tbl_name):
                raise AsOfAssertionError(
                    f"{tbl_name} contains rows without surveys table to verify closed_at <= {cutoff}"
                )


def apply_as_of_cut(loaded: LoadedWorkbook, as_of: datetime.date) -> CutResult:
    """Verify snapshot as_of, apply per-table cut rules, assert invariants, and return CutResult."""
    cutoff = _normalize_as_of(as_of)
    as_of_month = cutoff.strftime("%Y-%m")

    for row in loaded.tables.get("employees_current", []):
        snap_as_of = row.get("as_of")
        if snap_as_of is not None and snap_as_of != cutoff:
            raise AsOfMismatchError(
                f"Workbook employees_current.as_of={snap_as_of!r} mismatches requested as_of={cutoff!r}"
            )

    cut_tables: dict[str, list[dict[str, Any]]] = {}
    dropped_counts: dict[str, int] = {}

    if "employees_current" in loaded.tables:
        cut_tables["employees_current"] = [dict(r) for r in loaded.tables["employees_current"]]
        dropped_counts["employees_current"] = 0

    if "employees_master" in loaded.tables:
        cut_tables["employees_master"] = [dict(r) for r in loaded.tables["employees_master"]]
        dropped_counts["employees_master"] = 0

    if "attendance_monthly" in loaded.tables:
        kept_att, drop_att = _filter_attendance(loaded.tables["attendance_monthly"], as_of_month)
        cut_tables["attendance_monthly"] = kept_att
        dropped_counts["attendance_monthly"] = drop_att

    if "performance_reviews" in loaded.tables:
        kept_pr: list[dict[str, Any]] = []
        drop_pr = 0
        for row in loaded.tables["performance_reviews"]:
            fin = row.get("finalized_at")
            if _is_final_review_status(row.get("status")) and fin is not None and fin <= cutoff:
                kept_pr.append(dict(row))
            else:
                drop_pr += 1
        cut_tables["performance_reviews"] = kept_pr
        dropped_counts["performance_reviews"] = drop_pr

    if "personnel_actions" in loaded.tables:
        kept_pa: list[dict[str, Any]] = []
        drop_pa = 0
        for row in loaded.tables["personnel_actions"]:
            eff = row.get("effective_date")
            if eff is not None and eff <= cutoff:
                kept_pa.append(dict(row))
            else:
                drop_pa += 1
        cut_tables["personnel_actions"] = kept_pa
        dropped_counts["personnel_actions"] = drop_pa

    if "promotion_reviews" in loaded.tables:
        kept_prom: list[dict[str, Any]] = []
        drop_prom = 0
        for row in loaded.tables["promotion_reviews"]:
            dec = row.get("decided_at")
            if dec is not None and dec <= cutoff:
                kept_prom.append(dict(row))
            else:
                drop_prom += 1
        cut_tables["promotion_reviews"] = kept_prom
        dropped_counts["promotion_reviews"] = drop_prom

    if "compensation" in loaded.tables:
        kept_comp, drop_comp = _filter_compensation(loaded.tables["compensation"], cutoff)
        cut_tables["compensation"] = kept_comp
        dropped_counts["compensation"] = drop_comp

    if "oncall_shifts" in loaded.tables:
        kept_oc: list[dict[str, Any]] = []
        drop_oc = 0
        for row in loaded.tables["oncall_shifts"]:
            wk = row.get("week_start")
            if wk is not None and wk <= cutoff:
                kept_oc.append(dict(row))
            else:
                drop_oc += 1
        cut_tables["oncall_shifts"] = kept_oc
        dropped_counts["oncall_shifts"] = drop_oc

    if "leave_requests" in loaded.tables:
        kept_lr, drop_lr = _filter_leave(loaded.tables["leave_requests"], cutoff)
        cut_tables["leave_requests"] = kept_lr
        dropped_counts["leave_requests"] = drop_lr

    if "training_enrollments" in loaded.tables:
        kept_tr: list[dict[str, Any]] = []
        drop_tr = 0
        for row in loaded.tables["training_enrollments"]:
            comp = row.get("completed_at")
            if comp is not None and comp <= cutoff:
                kept_tr.append(dict(row))
            else:
                drop_tr += 1
        cut_tables["training_enrollments"] = kept_tr
        dropped_counts["training_enrollments"] = drop_tr

    # Surveys cascade filter
    kept_survey_ids: set[Any] = set()
    if "surveys" in loaded.tables:
        kept_surv: list[dict[str, Any]] = []
        drop_surv = 0
        for row in loaded.tables["surveys"]:
            closed_at = row.get("closed_at")
            if closed_at is not None and closed_at <= cutoff:
                kept_surv.append(dict(row))
                if row.get("survey_id") is not None:
                    kept_survey_ids.add(row["survey_id"])
            else:
                drop_surv += 1
        cut_tables["surveys"] = kept_surv
        dropped_counts["surveys"] = drop_surv

    kept_question_ids: set[Any] = set()
    if "survey_questions" in loaded.tables:
        kept_sq: list[dict[str, Any]] = []
        drop_sq = 0
        for row in loaded.tables["survey_questions"]:
            if row.get("survey_id") in kept_survey_ids:
                kept_sq.append(dict(row))
                if row.get("question_id") is not None:
                    kept_question_ids.add(row["question_id"])
            else:
                drop_sq += 1
        cut_tables["survey_questions"] = kept_sq
        dropped_counts["survey_questions"] = drop_sq

    kept_response_ids: set[Any] = set()
    if "survey_responses" in loaded.tables:
        kept_sr: list[dict[str, Any]] = []
        drop_sr = 0
        for row in loaded.tables["survey_responses"]:
            if row.get("survey_id") in kept_survey_ids:
                kept_sr.append(dict(row))
                if row.get("response_id") is not None:
                    kept_response_ids.add(row["response_id"])
            else:
                drop_sr += 1
        cut_tables["survey_responses"] = kept_sr
        dropped_counts["survey_responses"] = drop_sr

    if "survey_answers" in loaded.tables:
        has_resp = "survey_responses" in loaded.tables
        has_ques = "survey_questions" in loaded.tables
        kept_sa: list[dict[str, Any]] = []
        drop_sa = 0
        for row in loaded.tables["survey_answers"]:
            ok = bool(kept_survey_ids)
            if ok and has_resp:
                ok = row.get("response_id") in kept_response_ids
            if ok and has_ques:
                ok = row.get("question_id") in kept_question_ids
            if ok:
                kept_sa.append(dict(row))
            else:
                drop_sa += 1
        cut_tables["survey_answers"] = kept_sa
        dropped_counts["survey_answers"] = drop_sa

    if "exit_labels" in loaded.tables:
        cut_tables["exit_labels"] = [dict(r) for r in loaded.tables["exit_labels"]]
        dropped_counts["exit_labels"] = 0

    # Cut audit_tables identically
    cut_audit_tables: dict[str, list[dict[str, Any]]] = {
        "employees": [dict(r) for r in loaded.audit_tables.get("employees", [])],
    }
    if "attendance_sick_days" in loaded.audit_tables:
        kept_sick, _ = _filter_attendance(
            loaded.audit_tables["attendance_sick_days"], as_of_month
        )
        cut_audit_tables["attendance_sick_days"] = kept_sick
    else:
        cut_audit_tables["attendance_sick_days"] = []

    if "health_leave_requests" in loaded.audit_tables:
        kept_hl, drop_hl = _filter_leave(
            loaded.audit_tables["health_leave_requests"], cutoff
        )
        cut_audit_tables["health_leave_requests"] = kept_hl
        if drop_hl > 0 or "leave_requests" in dropped_counts:
            dropped_counts["leave_requests"] = dropped_counts.get("leave_requests", 0) + drop_hl
    else:
        cut_audit_tables["health_leave_requests"] = []

    assert_as_of_cut(cut_tables, cutoff)
    assert_as_of_cut(cut_audit_tables, cutoff)

    return CutResult(
        tables=cut_tables,
        audit_tables=cut_audit_tables,
        dropped_counts=dropped_counts,
        as_of=cutoff,
        survey_identified=loaded.survey_identified,
        column_classes=copy.deepcopy(loaded.column_classes),
    )
