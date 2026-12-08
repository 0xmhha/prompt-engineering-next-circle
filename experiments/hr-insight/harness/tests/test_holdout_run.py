"""TDD tests for one-shot holdout evaluator (Step 8 — Acceptance 2 & 3, FR-27, FR-41, D18)."""

from __future__ import annotations

import ast
import datetime
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

EXP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = EXP_DIR.parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "hr-insight"
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"

for _p in (EXP_DIR, ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from harness.stats import canonical_sha256_file  # noqa: E402

_canonical_mod = importlib.import_module("hr_insight.canonical")
_cut_mod = importlib.import_module("hr_insight.cut")
canonical_sha256 = _canonical_mod.canonical_sha256
AsOfAssertionError = _cut_mod.AsOfAssertionError
AsOfMismatchError = _cut_mod.AsOfMismatchError


def _col_letters(idx: int) -> str:
    out = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _escape_xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _sheet_xml(headers: list[str], rows: list[list[Any]]) -> str:
    def _cell(ref: str, val: Any) -> str:
        if val is None:
            return ""
        if isinstance(val, bool):
            return f'<c r="{ref}" t="b"><v>{"1" if val else "0"}</v></c>'
        if isinstance(val, (int, float)):
            return f'<c r="{ref}"><v>{val}</v></c>'
        if isinstance(val, (datetime.date, datetime.datetime)):
            iso = val.date().isoformat() if isinstance(val, datetime.datetime) else val.isoformat()
            return f'<c r="{ref}" t="d"><v>{iso}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{_escape_xml(str(val))}</t></is></c>'

    row_xmls: list[str] = []
    hdr_cells = "".join(_cell(f"{_col_letters(i)}1", h) for i, h in enumerate(headers))
    row_xmls.append(f'<row r="1">{hdr_cells}</row>')
    for r_idx, row in enumerate(rows, start=2):
        cells = "".join(
            _cell(f"{_col_letters(c_idx)}{r_idx}", val)
            for c_idx, val in enumerate(row)
            if val is not None
        )
        row_xmls.append(f'<row r="{r_idx}">{cells}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xmls)}</sheetData>"
        "</worksheet>"
    )


def _write_dummy_xlsx(path: Path, sheets_spec: list[tuple[str, list[str], list[list[Any]]]]) -> None:
    buf = io.BytesIO()
    ct_parts = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    sheet_elems: list[str] = []
    wb_rels: list[str] = []
    files: dict[str, bytes | str] = {}

    for idx, (name, headers, rows) in enumerate(sheets_spec, start=1):
        rid = f"rId{idx}"
        sheet_elems.append(
            f'<sheet name="{_escape_xml(name)}" sheetId="{idx}" r:id="{rid}"/>'
        )
        wb_rels.append(
            f'<Relationship Id="{rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        ct_parts.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        files[f"xl/worksheets/sheet{idx}.xml"] = _sheet_xml(headers, rows)

    files["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(ct_parts)
        + "</Types>"
    )
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    files["xl/workbook.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<workbookPr date1904="0"/>'
        "<sheets>" + "".join(sheet_elems) + "</sheets>"
        "</workbook>"
    )
    files["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(wb_rels)
        + "</Relationships>"
    )

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for member, data in files.items():
            zf.writestr(member, data.encode("utf-8") if isinstance(data, str) else data)
    path.write_bytes(buf.getvalue())


def _build_synthetic_holdout_workbook(
    path: Path,
    *,
    mode: str = "realistic",
    n_active: int = 60,
    n_on_leave: int = 3,
    as_of_str: str = "2026-04-30",
    snapshot_as_of_override: str | None = None,
    survey_mode: str = "aligned",
    invert_band_ordering: bool = False,
) -> None:
    """Build a synthetic 15-sheet holdout workbook with distractor columns and post-as_of rows.

    Strictly synthetic dummy data:
      - Employees 0 .. n_active//3 - 1 are high-risk profile on HRIS signals (S1, S2a, S4, S5, S6).
      - Employees n_active//3 .. 2*n_active//3 - 1 are medium-risk profile.
      - Remaining active employees are low-risk profile.
      - On-leave employees ('휴직') are appended and must be excluded per D24/FR-9a.
      - Competing exits ('비자발적', '계약만료') are planted and must NEVER count as voluntary.
      - Post-as_of rows are planted in attendance, reviews, actions, and surveys.
    """
    as_of_val = snapshot_as_of_override or as_of_str
    n_high = max(1, n_active // 10)
    n_med = max(1, n_active // 5)

    emp_current_rows: list[list[Any]] = []
    emp_master_rows: list[list[Any]] = []
    comp_rows: list[list[Any]] = []
    promo_rows: list[list[Any]] = []
    action_rows: list[list[Any]] = []
    perf_rows: list[list[Any]] = []
    att_rows: list[list[Any]] = []
    leave_rows: list[list[Any]] = []
    train_rows: list[list[Any]] = []
    oncall_rows: list[list[Any]] = []
    survey_resp_rows: list[list[Any]] = []
    survey_ans_rows: list[list[Any]] = []
    label_rows: list[list[Any]] = []

    comp_id = 1
    promo_id = 1
    act_id = 1
    rev_id = 1
    leave_id = 1
    resp_id = 1
    ans_id = 1

    months_pre = [
        "2025-05", "2025-06", "2025-07", "2025-08", "2025-09", "2025-10",
        "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
    ]
    months_post = ["2026-05", "2026-06"]

    # Pre-as_of voluntary exit & team lead change in TeamA for S7a/S7b signal contrast
    action_rows.append([f"ACT-{act_id:04d}", "D0001", "2026-02-10", "팀장변경", "TeamA 팀장변경"])
    act_id += 1
    action_rows.append([f"ACT-{act_id:04d}", "D9999", "2026-03-01", "자발적퇴사", "TeamA 퇴사"])
    act_id += 1
    # Post-as_of action leakage trap
    action_rows.append([f"ACT-{act_id:04d}", "D0025", "2026-06-15", "팀장변경", "TeamB 팀장변경"])
    act_id += 1

    total_rows = n_active + n_on_leave
    for idx in range(total_rows):
        eid = f"D{idx + 1:04d}"
        is_on_leave = idx >= n_active
        tier = "low"
        if not is_on_leave:
            if idx < n_high:
                tier = "high"
            elif idx < n_high + n_med:
                tier = "medium"

        if is_on_leave:
            div = "DivA"
            team = "TeamA"
            status = "휴직"
            emp_type = "정규직"
            contract_end = None
            tenure = 3.0
            hire_dt = "2023-04-30"
            rating = "B"
            prev_rating = "B"
            salary = 5500.0
            raise_pct = 3.0
            promo_res = "승진"
        elif tier == "high":
            div = "DivA"
            team = "TeamA"
            status = "재직"
            emp_type = "정규직"
            contract_end = None
            tenure = 0.6  # S1 = 1
            hire_dt = "2025-09-20"
            rating = "A"
            prev_rating = "S"  # S3 = 1 (drop S -> A)
            salary = 5000.0
            raise_pct = 1.0  # S2a = 1 (with band 4500..6500 -> compa < 1.0)
            promo_res = "보류"  # S4 = 1.0 (held back + S/A)
        elif tier == "medium":
            div = "DivB"
            team = "TeamB"
            status = "재직"
            emp_type = "정규직"
            contract_end = None
            tenure = 2.5
            hire_dt = "2023-10-15"
            rating = "B"
            prev_rating = "A" if idx % 2 == 0 else "B"
            salary = 5100.0
            raise_pct = 2.0
            promo_res = "보류" if idx % 2 == 0 else "승진"
        else:
            div = "DivB"
            team = "TeamSmall" if idx < n_high + n_med + 4 else "TeamC"
            status = "재직"
            emp_type = "기간제(계약직)" if idx % 10 == 0 else "정규직"
            contract_end = "2026-07-15" if emp_type == "기간제(계약직)" else None
            tenure = 5.0
            hire_dt = "2021-04-30"
            rating = "B"
            prev_rating = "B"
            salary = 6300.0
            raise_pct = 6.0
            promo_res = "승진"

        emp_current_rows.append(
            [
                eid, as_of_val, f"가상직원{idx + 1:03d}", div, team, "개발", 3, "과장",
                "엔지니어", "주간", emp_type, contract_end, status, salary, hire_dt,
                tenure, 30 + (idx % 15), 15.0, 4.0, rating,
                f"F{(idx % 4) + 1}", f"Z{(idx % 3) + 1}",  # Distractor columns (FR-24)
            ]
        )
        emp_master_rows.append(
            [
                eid, f"가상직원{idx + 1:03d}", "F" if idx % 2 == 0 else "M",
                "1993-05-10", hire_dt, "공채", "공개채용", "학사", "KR", "미혼", "서울시 강남구",
            ]
        )

        # Compensation rows (hire row + regular raise row)
        comp_rows.append(
            [
                f"C-{comp_id:04d}", eid, hire_dt, None, salary - 200.0, "P3",
                4500.0, 6500.0, "입사", 0.0, hire_dt,
            ]
        )
        comp_id += 1
        comp_rows.append(
            [
                f"C-{comp_id:04d}", eid, "2026-03-01", "2027-02-28", salary, "P3",
                4500.0, 6500.0, "정기인상", raise_pct, "2026-03-01",
            ]
        )
        comp_id += 1

        # Promotion reviews (pre-as_of contrast + post-as_of future decision trap)
        promo_rows.append(
            [
                f"PR-{promo_id:04d}", eid, 2026, 3, 4, True, promo_res,
                "심사", "2026-02-15", "2026-05-15",  # decided <= as_of, future effective_date kept
            ]
        )
        promo_id += 1

        # Performance reviews: two finalized pre-as_of cycles + one post-as_of cycle (dropped!)
        perf_rows.append([f"R-{rev_id:04d}", "2025-H1", eid, "MGR1", "확정", 4.0, prev_rating, prev_rating, "2025-07-15"])
        rev_id += 1
        perf_rows.append([f"R-{rev_id:04d}", "2025-H2", eid, "MGR1", "확정", 4.0, rating, rating, "2026-01-15"])
        rev_id += 1
        perf_rows.append([f"R-{rev_id:04d}", "2026-H1", eid, "MGR1", "확정", 2.0, "D", "D", "2026-07-20"])
        rev_id += 1

        # Attendance monthly (12 pre-as_of months + 2 post-as_of months)
        for m_idx, ym in enumerate(months_pre):
            if is_on_leave:
                ab, ot = 0.0, 0.0
            elif tier == "high":
                ab = 0.0 if m_idx < 6 else 1.0  # trailing 6m = 6.0 > prior 0.0 -> S5 = 1
                ot = 10.0 if m_idx < 9 else 30.0  # trailing 3m = 30 > 1.25*10 & > median -> S6 = 1
            elif tier == "medium":
                ab = 0.0
                ot = 15.0 if m_idx < 9 else (22.0 if idx % 2 == 0 else 14.0)
            else:
                ab = 0.0
                ot = 12.0
            att_rows.append([eid, ym, 20.0, 20.0 - ab, ot, 0, ab, 0.0, 160.0 + ot])

        for ym in months_post:
            # Post-as_of trap: extreme overtime/absences for low-tier employees
            att_rows.append([eid, ym, 20.0, 15.0, 80.0, 5, 5.0, 0.0, 200.0])

        # Leave requests (both regular and protected sick leave)
        leave_rows.append([f"L-{leave_id:04d}", eid, "연차", "2026-02-01", 1.0, "승인", "2026-01-20"])
        leave_id += 1
        if idx % 6 == 0:
            leave_rows.append([f"L-{leave_id:04d}", eid, "병가", "2026-03-10", 2.0, "승인", "2026-03-11"])
            leave_id += 1

        train_rows.append([f"TR-{idx + 1:04d}", eid, "SEC101", "수료", "2026-02-20", 4.0])
        oncall_rows.append([f"OC-{idx + 1:04d}", eid, "2026-03-02"])

        # Survey responses & answers for two closed pre-as_of waves (W1, W2)
        for wave_id, wave_base in (("W1", 4.0), ("W2", 4.0)):
            rid = f"SR-{resp_id:04d}"
            resp_id += 1
            survey_resp_rows.append([rid, wave_id, eid, "응답"])
            if survey_mode == "aligned":
                is_low_sat = (tier == "high")
            elif survey_mode == "strong_only_survey":
                # Survey signals accurately flag minority (idx % 3 == 1), independent of HRIS tier
                is_low_sat = (idx % 3 == 1 and idx % 10 != 0 and idx != n_active - 1)
            elif survey_mode == "noisy":
                # Deliberately opposite/uninformative for exits
                is_low_sat = (tier == "low")
            else:
                is_low_sat = False

            if wave_id == "W1":
                q1_val = 4
                q2_val = 4
                q9_val = 7
            else:
                q1_val = 1 if is_low_sat else 5
                q2_val = 1 if is_low_sat else 5
                q9_val = 1 if is_low_sat else 9

            survey_ans_rows.append([f"A-{ans_id:04d}", rid, f"{wave_id}_Q01", eid, q1_val])
            ans_id += 1
            survey_ans_rows.append([f"A-{ans_id:04d}", rid, f"{wave_id}_Q02", eid, q2_val])
            ans_id += 1
            survey_ans_rows.append([f"A-{ans_id:04d}", rid, f"{wave_id}_Q09", eid, q9_val])
            ans_id += 1

        # Exit labels (only active employees' outcomes are evaluated; plant on-leave labels too)
        vol_exit = 0
        non_vol_type = ""
        exit_dt = ""
        l_90 = 0
        l_180 = 0

        if is_on_leave:
            # Plant an on-leave voluntary exit that MUST be ignored per D24/FR-9a
            vol_exit = 1
            non_vol_type = "자발적"
            exit_dt = "2026-06-01"
            l_90 = 1
            l_180 = 1
        elif mode == "realistic":
            if invert_band_ordering:
                # High tier has 0 exits; medium/low tiers exit frequently -> fails FR-41 band ordering beyond CI
                if tier == "medium" and (idx - n_high) < n_med - 1:
                    vol_exit = 1
                elif tier == "low" and idx % 10 != 0 and idx != n_active - 1:
                    vol_exit = 1
            elif survey_mode == "strong_only_survey":
                # Exits depend strictly on idx % 3 == 1 (survey), NOT HRIS tier -> HRIS fails, survey passes!
                if idx % 3 == 1 and idx % 10 != 0 and idx != n_active - 1:
                    vol_exit = 1
            else:
                # Strong monotone voluntary exit gradient: High ~83%, Medium ~33%, Low ~5%
                if tier == "high" and idx < max(1, n_high - 1):
                    vol_exit = 1
                elif tier == "medium" and (idx - n_high) < max(2, n_med // 3):
                    vol_exit = 1
                elif tier == "low" and (idx - n_high - n_med) in (1, 2):
                    vol_exit = 1
        elif mode == "weak":
            # Uninformative uniform rate across tiers -> CI_low <= 0.50
            if idx % 4 == 1 and idx % 10 != 0 and idx != n_active - 1:
                vol_exit = 1
        elif mode == "null_pass":
            # Random / uniform outcomes (AUC ~ 0.50)
            if idx % 4 == 1 and idx % 10 != 0 and idx != n_active - 1:
                vol_exit = 1
        elif mode == "null_leaky":
            # Bad control: exits strongly correlate with high/medium tier (CI_low > 0.50) -> triggers halt_release!
            if tier == "high" and idx < max(1, n_high - 1):
                vol_exit = 1
            elif tier == "medium" and (idx - n_high) < max(2, n_med // 2):
                vol_exit = 1
            elif tier == "low" and (idx - n_high - n_med) == 1:
                vol_exit = 1
        elif mode == "shift_reversed":
            # Reversed effect: Low tier exits more than High tier -> AUC < 0.50 -> control_failed=True
            if tier == "low" and idx % 10 != 0 and idx != n_active - 1 and (idx - n_high - n_med) < 25:
                vol_exit = 1

        if vol_exit == 1:
            left_flag = 1
            left_type = non_vol_type or ("자발적 퇴사" if idx % 2 == 0 else "자발적")
            left_date = exit_dt or ("2026-06-15" if idx % 3 != 0 else "2026-09-15")
            l_90 = 1 if left_date <= "2026-07-29" else 0
            l_180 = 1
        elif not is_on_leave and tier == "low" and emp_type == "기간제(계약직)":
            # Competing contract_end exit -> MUST NOT count as voluntary positive!
            left_flag = 1
            left_type = "계약만료"
            left_date = "2026-07-15"
            l_90 = 1
            l_180 = 1
        elif not is_on_leave and idx == n_active - 1:
            # Competing involuntary exit -> MUST NOT count as voluntary positive!
            left_flag = 1
            left_type = "비자발적"
            left_date = "2026-06-20"
            l_90 = 1
            l_180 = 1
        else:
            left_flag = 0
            left_type = ""
            left_date = ""
            l_90 = 0
            l_180 = 0

        label_rows.append(
            [eid, left_flag, l_90, l_180, left_date, left_type, "2026-10-27", "synthetic_dummy"]
        )

    surveys_rows = [
        ["W1", "2025-10-15"],
        ["W2", "2026-03-20"],
        ["W3", "2026-06-30"],  # Post-as_of survey wave trap!
    ]
    survey_q_rows = [
        ["W1", "W1_Q01", 1, "몰입", "likert5"],
        ["W1", "W1_Q02", 2, "관리자", "likert5"],
        ["W1", "W1_Q09", 9, "추천의향", "nps0_10"],
        ["W2", "W2_Q01", 1, "몰입", "likert5"],
        ["W2", "W2_Q02", 2, "관리자", "likert5"],
        ["W2", "W2_Q09", 9, "추천의향", "nps0_10"],
        ["W3", "W3_Q01", 1, "몰입", "likert5"],
    ]

    sheets_spec: list[tuple[str, list[str], list[list[Any]]]] = [
        (
            "v_employees_current",
            [
                "employee_id", "as_of", "name", "division_name", "org_unit_name", "job_family",
                "grade_level", "grade_title", "role_title", "work_schedule", "employment_type",
                "contract_end_date", "employment_status", "base_annual_krw10k", "hire_date",
                "tenure_years", "age", "annual_leave_granted", "annual_leave_used", "last_rating",
                "work_floor", "seat_zone",
            ],
            emp_current_rows,
        ),
        (
            "hr_employees",
            [
                "employee_id", "name", "sex", "birth_date", "hire_date", "hire_type",
                "recruit_channel", "education", "nationality", "marital_status", "residence_district",
            ],
            emp_master_rows,
        ),
        (
            "hr_compensation_history",
            [
                "comp_id", "employee_id", "effective_from", "effective_to", "base_annual_krw10k",
                "pay_band_code", "band_min_krw10k", "band_max_krw10k", "change_reason",
                "change_pct", "recorded_at",
            ],
            comp_rows,
        ),
        (
            "hr_promotion_reviews",
            [
                "promotion_review_id", "employee_id", "review_year", "from_level", "to_level",
                "eligible", "result", "reason", "decided_at", "effective_date",
            ],
            promo_rows,
        ),
        (
            "hr_personnel_actions",
            ["action_id", "employee_id", "effective_date", "action_type", "description"],
            action_rows,
        ),
        (
            "hr_performance_reviews",
            [
                "review_id", "cycle_id", "employee_id", "reviewer_ref", "status",
                "self_score", "manager_rating", "final_rating", "finalized_at",
            ],
            perf_rows,
        ),
        (
            "v_attendance_monthly",
            [
                "employee_id", "pay_month", "scheduled_days", "attended_days",
                "overtime_hours", "late_count", "absent_days", "sick_days", "recognized_hours",
            ],
            att_rows,
        ),
        (
            "hr_leave_requests",
            [
                "request_id", "employee_id", "leave_type", "start_date",
                "requested_days", "status", "requested_at",
            ],
            leave_rows,
        ),
        (
            "hr_training_enrollments",
            ["enrollment_id", "employee_id", "course_code", "status", "completed_at", "hours"],
            train_rows,
        ),
        (
            "hr_oncall_shifts",
            ["oncall_shift_id", "employee_id", "week_start"],
            oncall_rows,
        ),
        ("hr_surveys", ["survey_id", "closed_at"], surveys_rows),
        ("hr_survey_questions", ["survey_id", "question_id", "seq", "dimension", "scale"], survey_q_rows),
        ("hr_survey_responses", ["response_id", "survey_id", "employee_id", "status"], survey_resp_rows),
        ("hr_survey_answers", ["answer_id", "response_id", "question_id", "employee_id", "value"], survey_ans_rows),
        (
            "퇴사라벨",
            [
                "employee_id", "left", "left_any_90d", "left_any_180d",
                "left_date", "left_type", "observed_until", "label_definition",
            ],
            label_rows,
        ),
    ]
    _write_dummy_xlsx(path, sheets_spec)


_DEFAULT_IDS = ["S1", "S2a", "S2b", "S3", "S4", "S5", "S6", "S7a", "S7b"]
_SURVEY_IDS = _DEFAULT_IDS + ["S8a", "S8b", "S8c"]
_RESEARCH_WEIGHTS = {
    "S1": 2.0,
    "S2a": 3.0,
    "S2b": 1.0,
    "S3": 1.0,
    "S4": 2.0,
    "S5": 2.0,
    "S6": 1.0,
    "S7a": 2.0,
    "S7b": 2.0,
    "S8a": 2.0,
    "S8b": 2.0,
    "S8c": 1.0,
}


def _make_frozen_model(
    *,
    family: str = "M1",
    horizon_days: int = 180,
    na_strategy: str = "unscaled",
    weights: dict[str, float] | None = None,
    feature_ids: list[str] | None = None,
    standardization: dict[str, Any] | None = None,
    m2_groups: dict[str, list[str]] | None = None,
    m0_config: dict[str, Any] | None = None,
    calibration_slope: float = 0.35,
    calibration_intercept_fixture: float | None = None,
    survey_variant: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ids = list(feature_ids or _DEFAULT_IDS)
    rw = {k: float(_RESEARCH_WEIGHTS[k]) for k in ids if k in _RESEARCH_WEIGHTS}
    w = dict(weights) if weights is not None else dict(rw)
    directions = {k: 1 for k in ids}
    payload: dict[str, Any] = {
        "version": "scorecard-v1",
        "family": family,
        "horizon_days": horizon_days,
        "features": {
            "ids": ids,
            "directions": directions,
            "weights": w,
            "research_weights": rw,
            "m2_groups": m2_groups,
            "standardization": standardization,
            "m0_config": m0_config,
        },
        "na_strategy": na_strategy,
        "calibration_slope": calibration_slope,
        "calibration_intercept_fixture": calibration_intercept_fixture,
        "survey_variant": survey_variant,
        "research_attempt": {
            "attempt_id": "EXP-01",
            "log_line_sha256": "e" * 64,
        },
    }
    payload["sha256"] = canonical_sha256(payload)
    return payload


def _make_survey_variant(
    *,
    family: str = "M1",
    horizon_days: int = 180,
    na_strategy: str = "unscaled",
    weights: dict[str, float] | None = None,
    calibration_slope: float = 0.40,
) -> dict[str, Any]:
    ids = list(_SURVEY_IDS)
    rw = {k: float(_RESEARCH_WEIGHTS[k]) for k in ids}
    w = dict(weights) if weights is not None else dict(rw)
    return {
        "version": "scorecard-v1-survey",
        "family": family,
        "horizon_days": horizon_days,
        "features": {
            "ids": ids,
            "directions": {k: 1 for k in ids},
            "weights": w,
            "research_weights": rw,
            "m2_groups": None,
            "standardization": None,
            "m0_config": None,
        },
        "na_strategy": na_strategy,
        "calibration_slope": calibration_slope,
        "research_attempt": {
            "attempt_id": "EXP-12",
            "log_line_sha256": "f" * 64,
        },
    }


def _setup_workspace(
    tmp_dir: Path,
    *,
    realistic_mode: str = "realistic",
    null_mode: str = "null_pass",
    shift_mode: str = "shift_reversed",
    survey_mode: str = "aligned",
    invert_band_ordering: bool = False,
    model_payload: dict[str, Any] | None = None,
    snapshot_as_of_override: str | None = None,
    include_prereg_hash: bool = False,
) -> dict[str, Path]:
    wb_real = tmp_dir / "H_realistic.xlsx"
    wb_null = tmp_dir / "H_null.xlsx"
    wb_shift = tmp_dir / "H_shift.xlsx"

    _build_synthetic_holdout_workbook(
        wb_real,
        mode=realistic_mode,
        survey_mode=survey_mode,
        invert_band_ordering=invert_band_ordering,
        snapshot_as_of_override=snapshot_as_of_override,
    )
    _build_synthetic_holdout_workbook(wb_null, mode=null_mode, survey_mode=survey_mode)
    _build_synthetic_holdout_workbook(wb_shift, mode=shift_mode, survey_mode=survey_mode)

    model_path = tmp_dir / "scorecard-v1-frozen.json"
    model_obj = model_payload if model_payload is not None else _make_frozen_model()
    model_path.write_text(json.dumps(model_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    hashes_obj: dict[str, Any] = {
        "holdouts": {
            "H_realistic": canonical_sha256_file(wb_real),
            "H_null": canonical_sha256_file(wb_null),
            "H_shift": canonical_sha256_file(wb_shift),
        }
    }
    prereg_path = tmp_dir / "preregistration.json"
    if include_prereg_hash:
        prereg_path.write_text('{"version":"test"}', encoding="utf-8")
        hashes_obj["preregistration_sha256"] = canonical_sha256_file(prereg_path)

    hashes_path = tmp_dir / "holdout-hashes.json"
    hashes_path.write_text(json.dumps(hashes_obj, indent=2), encoding="utf-8")

    return {
        "model": model_path,
        "hashes": hashes_path,
        "realistic": wb_real,
        "null": wb_null,
        "shift": wb_shift,
        "out": tmp_dir / "holdout-result.json",
        "lock": tmp_dir / ".holdout.lock",
        "prereg": prereg_path,
    }


class TestHoldoutRunStdlib(unittest.TestCase):
    """Verify holdout_run.py uses Python 3.11+ stdlib only (plus harness.*)."""

    def test_ast_stdlib_only_imports(self) -> None:
        holdout_py = EXP_DIR / "harness" / "holdout_run.py"
        self.assertTrue(holdout_py.is_file(), f"Missing {holdout_py}")
        allowed = set(sys.stdlib_module_names) | {"harness"}
        tree = ast.parse(holdout_py.read_text(encoding="utf-8"), filename=str(holdout_py))
        violations: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top not in allowed:
                        violations.append(f"import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    continue
                if node.module is not None:
                    top = node.module.split(".")[0]
                    if top not in allowed:
                        violations.append(f"from {node.module} import ...")
        self.assertEqual(violations, [], f"Disallowed imports in holdout_run.py: {violations}")

    def test_python_version_guard_returns_3_for_old_python(self) -> None:
        from harness.holdout_run import check_python_version

        with mock.patch("sys.stderr", new_callable=io.StringIO) as buf:
            code = check_python_version((3, 10, 14))
        self.assertEqual(code, 3)
        self.assertIn("3.11", buf.getvalue())
        self.assertEqual(check_python_version((3, 11, 0)), 0)


class TestHoldoutRunPreRunGates(unittest.TestCase):
    """Test frozen model tamper check, holdout hash verification (FR-27), and single-run lock."""

    def test_hash_mismatch_fails_before_opening_workbook(self) -> None:
        from harness.holdout_run import HoldoutVerificationError, run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp))
            # Tamper H_null workbook bytes AFTER hashes were written
            paths["null"].write_bytes(paths["null"].read_bytes() + b"tamper")

            with mock.patch(
                "hr_insight.xlsx.inspect_workbook",
                side_effect=AssertionError("Workbook must NOT be opened when SHA-256 mismatches"),
            ):
                with self.assertRaises(HoldoutVerificationError):
                    run_holdout_evaluation(
                        model_path=paths["model"],
                        hashes_path=paths["hashes"],
                        realistic_path=paths["realistic"],
                        null_path=paths["null"],
                        shift_path=paths["shift"],
                        as_of="2026-04-30",
                        out_path=paths["out"],
                        lock_path=paths["lock"],
                    )
            self.assertFalse(paths["out"].exists())
            self.assertFalse(paths["lock"].exists())

    def test_malformed_hashes_json_or_prereg_mismatch_fails(self) -> None:
        from harness.holdout_run import HoldoutVerificationError, run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp), include_prereg_hash=True)
            # Non-hex digest in holdout-hashes.json
            bad = json.loads(paths["hashes"].read_text(encoding="utf-8"))
            bad["holdouts"]["H_shift"] = "not-a-64-hex-sha"
            paths["hashes"].write_text(json.dumps(bad), encoding="utf-8")

            with self.assertRaises(HoldoutVerificationError):
                run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                )

            # Fix holdout hash, tamper preregistration file
            good = json.loads(paths["hashes"].read_text(encoding="utf-8"))
            good["holdouts"]["H_shift"] = canonical_sha256_file(paths["shift"])
            paths["hashes"].write_text(json.dumps(good), encoding="utf-8")
            paths["prereg"].write_text('{"version":"tampered"}', encoding="utf-8")

            with self.assertRaises(HoldoutVerificationError):
                run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                    preregistration_path=paths["prereg"],
                )

    def test_tampered_or_missing_frozen_model_hash_fails_first(self) -> None:
        from harness.holdout_run import HoldoutVerificationError, run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp))
            model = json.loads(paths["model"].read_text(encoding="utf-8"))
            model["calibration_slope"] = 0.99  # Tamper without updating sha256
            paths["model"].write_text(json.dumps(model), encoding="utf-8")

            with mock.patch(
                "hr_insight.xlsx.inspect_workbook",
                side_effect=AssertionError("Workbook must NOT be opened on tampered model"),
            ):
                with self.assertRaises(HoldoutVerificationError):
                    run_holdout_evaluation(
                        model_path=paths["model"],
                        hashes_path=paths["hashes"],
                        realistic_path=paths["realistic"],
                        null_path=paths["null"],
                        shift_path=paths["shift"],
                        as_of="2026-04-30",
                        out_path=paths["out"],
                        lock_path=paths["lock"],
                    )

            # Missing sha256 key also fails
            del model["sha256"]
            paths["model"].write_text(json.dumps(model), encoding="utf-8")
            with self.assertRaises(HoldoutVerificationError):
                run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                )

    def test_second_run_refused_by_lock_file_and_cli_nonzero(self) -> None:
        from harness.holdout_run import HoldoutLockedError, run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp))
            res = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertEqual(res["status"], "passed")
            self.assertTrue(paths["lock"].is_file())
            lock_data = json.loads(paths["lock"].read_text(encoding="utf-8"))
            self.assertIn("model_sha256", lock_data)
            self.assertIn("result_path", lock_data)
            self.assertIn("status", lock_data)
            self.assertTrue("timestamp" in lock_data or "locked_at" in lock_data)

            # Direct Python second invocation refused
            with self.assertRaises(HoldoutLockedError):
                run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                )

            # CLI second invocation exits non-zero
            cmd = [
                sys.executable,
                str(EXP_DIR / "harness" / "holdout_run.py"),
                "--model", str(paths["model"]),
                "--hashes", str(paths["hashes"]),
                "--realistic", str(paths["realistic"]),
                "--null", str(paths["null"]),
                "--shift", str(paths["shift"]),
                "--as-of", "2026-04-30",
                "--out", str(paths["out"]),
                "--lock-file", str(paths["lock"]),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)


class TestHoldoutRunSemanticsAndModels(unittest.TestCase):
    """Test Acceptance 2/3 verdicts, H_null halt isolation, H_shift delta, D18, FR-41, M0/M1/M2/M3."""

    def test_acceptance2_pass_and_exclusion_of_on_leave_and_competing_exits(self) -> None:
        from harness.holdout_run import run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            model_obj = _make_frozen_model(
                family="M1",
                horizon_days=180,
                calibration_intercept_fixture=-1.5,
            )
            paths = _setup_workspace(Path(tmp), model_payload=model_obj)
            res = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
                evaluated_at="2026-12-08T10:00:00Z",
            )
            self.assertTrue(paths["out"].is_file())
            written = json.loads(paths["out"].read_text(encoding="utf-8"))
            self.assertEqual(written, res)

            # Required top-level schema
            for key in (
                "model_version",
                "model_sha256",
                "horizon_days",
                "status",
                "halt_release",
                "evaluated_at",
                "holdout_hashes",
                "realistic",
                "naive_baselines",
                "band_ordering",
                "controls",
                "survey_variant",
                "safety_violations",
            ):
                self.assertIn(key, res)

            self.assertEqual(res["model_sha256"], model_obj["sha256"])
            self.assertEqual(res["horizon_days"], 180)
            self.assertEqual(res["status"], "passed")
            self.assertFalse(res["halt_release"])
            self.assertFalse(res["h_null_control_failed"])
            self.assertEqual(res["safety_violations"], [])
            self.assertIsNone(res["survey_variant"])

            # D24/FR-9a: 3 on-leave excluded -> 60 scored active employees
            real = res["realistic"]
            self.assertEqual(real["n_scored"], 60)
            self.assertEqual(real["n_on_leave"], 3)
            self.assertGreater(real["ci_low"], 0.50)

            # FR-9: competing exits (계약만료 + 비자발적) excluded from voluntary positives
            self.assertGreater(real["competing_exits"]["contract_end"], 0)
            self.assertGreater(real["competing_exits"]["involuntary"], 0)
            self.assertEqual(real["n_pos"], real["competing_exits"]["voluntary"])
            self.assertEqual(real["n_pos"] + real["n_neg"], 60)

            # Fixture intercept diagnostics labelled separately when provided
            self.assertIsNotNone(real["fixture_intercept_diagnostics"])
            self.assertEqual(real["intercept_source"], "observed_rate_bisection")

            # FR-41 band ordering on H_realistic
            self.assertTrue(res["band_ordering"]["passed"])

            # Acceptance 2 naive single-feature baselines reported as diagnostics
            self.assertIn("S1", res["naive_baselines"])
            self.assertIn("S2a", res["naive_baselines"])

            # Controls: H_null passes control (ci_low <= 0.50), H_shift fails control (ci_low <= 0.50)
            h_null = res["controls"]["h_null"]
            self.assertTrue(h_null["passed"])
            self.assertFalse(h_null["h_null_control_failed"])
            self.assertLessEqual(h_null["ci_low"], 0.50)

            h_shift = res["controls"]["h_shift"]
            self.assertTrue(h_shift["control_failed"])
            self.assertLessEqual(h_shift["ci_low"], 0.50)
            self.assertAlmostEqual(
                h_shift["delta_auc_vs_realistic"],
                h_shift["auc"] - real["auc"],
                places=6,
            )

            # Zero employee IDs or names leaked into holdout-result.json
            serialized = paths["out"].read_text(encoding="utf-8")
            self.assertNotIn("가상직원", serialized)
            self.assertNotIn("D0001", serialized)

    def test_acceptance2_fails_when_realistic_ci_low_at_or_below_half(self) -> None:
        from harness.holdout_run import run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp), realistic_mode="weak")
            res = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertLessEqual(res["realistic"]["ci_low"], 0.50)
            self.assertEqual(res["status"], "failed")
            self.assertFalse(res["halt_release"])
            self.assertFalse(res["h_null_control_failed"])

    def test_h_null_control_failure_sets_halt_release_without_changing_acceptance2_status(self) -> None:
        """Per b4e1da4 correction: H_null failure sets halt_release=True, NOT status='failed'."""
        from harness.holdout_run import run_holdout_evaluation

        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp), realistic_mode="realistic", null_mode="null_leaky")
            res = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertGreater(res["realistic"]["ci_low"], 0.50)
            self.assertGreater(res["controls"]["h_null"]["ci_low"], 0.50)
            self.assertEqual(res["status"], "passed")
            self.assertTrue(res["halt_release"])
            self.assertTrue(res["h_null_control_failed"])
            self.assertFalse(res["controls"]["h_null"]["passed"])
            self.assertTrue(res["controls"]["h_null"]["control_failed"])

    def test_d18_survey_variant_never_flips_default_status(self) -> None:
        from harness.holdout_run import run_holdout_evaluation

        # Case 1: Default model FAILS HRIS realistic test, survey_variant PASSES -> status MUST stay 'failed'
        with tempfile.TemporaryDirectory() as tmp1:
            survey_var = _make_survey_variant(
                weights={
                    "S1": 0.0, "S2a": 0.0, "S2b": 0.0, "S3": 0.0, "S4": 0.0,
                    "S5": 0.0, "S6": 0.0, "S7a": 0.0, "S7b": 0.0,
                    "S8a": 3.0, "S8b": 3.0, "S8c": 2.0,
                }
            )
            model_obj = _make_frozen_model(survey_variant=survey_var)
            paths = _setup_workspace(
                Path(tmp1),
                realistic_mode="realistic",
                survey_mode="strong_only_survey",
                model_payload=model_obj,
            )
            res = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertEqual(res["status"], "failed")
            self.assertIsNotNone(res["survey_variant"])
            self.assertEqual(res["survey_variant"]["variant_status"], "passed")
            self.assertGreater(res["survey_variant"]["ci_low"], 0.50)

        # Case 2: Default model PASSES HRIS realistic test, survey_variant FAILS -> status MUST stay 'passed'
        with tempfile.TemporaryDirectory() as tmp2:
            survey_var_bad = _make_survey_variant(
                weights={
                    "S1": 0.0, "S2a": 0.0, "S2b": 0.0, "S3": 0.0, "S4": 0.0,
                    "S5": 0.0, "S6": 0.0, "S7a": 0.0, "S7b": 0.0,
                    "S8a": 3.0, "S8b": 3.0, "S8c": 2.0,
                }
            )
            model_obj2 = _make_frozen_model(survey_variant=survey_var_bad)
            paths2 = _setup_workspace(
                Path(tmp2),
                realistic_mode="realistic",
                survey_mode="noisy",
                model_payload=model_obj2,
            )
            res2 = run_holdout_evaluation(
                model_path=paths2["model"],
                hashes_path=paths2["hashes"],
                realistic_path=paths2["realistic"],
                null_path=paths2["null"],
                shift_path=paths2["shift"],
                as_of="2026-04-30",
                out_path=paths2["out"],
                lock_path=paths2["lock"],
            )
            self.assertEqual(res2["status"], "passed")
            self.assertIsNotNone(res2["survey_variant"])
            self.assertEqual(res2["survey_variant"]["variant_status"], "failed")
            self.assertLessEqual(res2["survey_variant"]["ci_low"], 0.50)

    def test_m0_and_m3_and_m2_and_90d_horizon_variants(self) -> None:
        from harness.holdout_run import run_holdout_evaluation

        # M0 unsupervised PC1 computed on holdout workbook's own features + 90d horizon
        with tempfile.TemporaryDirectory() as tmp_m0:
            m0_model = _make_frozen_model(
                family="M0",
                horizon_days=90,
                na_strategy="standardized_neutral",
                m0_config={
                    "power_iter_tol": 1e-10,
                    "power_iter_max_steps": 500,
                    "min_positive_loadings": 3,
                },
                calibration_slope=0.60,
            )
            paths = _setup_workspace(Path(tmp_m0), model_payload=m0_model)
            res_m0 = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertEqual(res_m0["horizon_days"], 90)
            self.assertEqual(res_m0["status"], "passed")
            self.assertIsNotNone(res_m0["realistic"]["m0_diagnostics"])
            self.assertIn("weights", res_m0["realistic"]["m0_diagnostics"])

        # M3 with standardized_neutral + frozen feature means/stds
        with tempfile.TemporaryDirectory() as tmp_m3:
            m3_weights = {fid: 0.4 for fid in _DEFAULT_IDS}
            std_cfg = {
                "means": {fid: 0.25 for fid in _DEFAULT_IDS},
                "stds": {fid: 0.40 for fid in _DEFAULT_IDS},
            }
            m3_model = _make_frozen_model(
                family="M3",
                horizon_days=180,
                na_strategy="standardized_neutral",
                weights=m3_weights,
                standardization=std_cfg,
                calibration_slope=1.0,
            )
            paths3 = _setup_workspace(Path(tmp_m3), model_payload=m3_model)
            res_m3 = run_holdout_evaluation(
                model_path=paths3["model"],
                hashes_path=paths3["hashes"],
                realistic_path=paths3["realistic"],
                null_path=paths3["null"],
                shift_path=paths3["shift"],
                as_of="2026-04-30",
                out_path=paths3["out"],
                lock_path=paths3["lock"],
            )
            self.assertEqual(res_m3["status"], "passed")
            self.assertGreater(res_m3["realistic"]["ci_low"], 0.50)

        # M2 with group weights + m2_groups
        with tempfile.TemporaryDirectory() as tmp_m2:
            m2_model = _make_frozen_model(
                family="M2",
                horizon_days=180,
                na_strategy="applicable_normalized",
                weights={"pay_career": 0.6, "behaviour_context": 0.4},
                m2_groups={
                    "pay_career": ["S2a", "S2b", "S3", "S4"],
                    "behaviour_context": ["S1", "S5", "S6", "S7a", "S7b"],
                },
                calibration_slope=1.0,
            )
            paths2 = _setup_workspace(Path(tmp_m2), model_payload=m2_model)
            res_m2 = run_holdout_evaluation(
                model_path=paths2["model"],
                hashes_path=paths2["hashes"],
                realistic_path=paths2["realistic"],
                null_path=paths2["null"],
                shift_path=paths2["shift"],
                as_of="2026-04-30",
                out_path=paths2["out"],
                lock_path=paths2["lock"],
            )
            self.assertEqual(res_m2["status"], "passed")

    def test_fr41_band_ordering_inversion_flagged_and_as_of_safety_violation_caught(self) -> None:
        from harness.holdout_run import run_holdout_evaluation

        # Inverted exits fail FR-41 band ordering
        with tempfile.TemporaryDirectory() as tmp_inv:
            paths = _setup_workspace(
                Path(tmp_inv),
                realistic_mode="realistic",
                invert_band_ordering=True,
            )
            res_inv = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertFalse(res_inv["band_ordering"]["passed"])
            self.assertGreater(len(res_inv["band_ordering"]["violations"]), 0)
            self.assertEqual(res_inv["status"], "failed")

        # AsOfMismatchError caught as safety violation -> status='failed', halt_release=True
        with tempfile.TemporaryDirectory() as tmp_mm:
            paths = _setup_workspace(
                Path(tmp_mm),
                snapshot_as_of_override="2026-05-01",
            )
            res_mm = run_holdout_evaluation(
                model_path=paths["model"],
                hashes_path=paths["hashes"],
                realistic_path=paths["realistic"],
                null_path=paths["null"],
                shift_path=paths["shift"],
                as_of="2026-04-30",
                out_path=paths["out"],
                lock_path=paths["lock"],
            )
            self.assertEqual(res_mm["status"], "failed")
            self.assertTrue(res_mm["halt_release"])
            self.assertGreater(len(res_mm["safety_violations"]), 0)
            self.assertEqual(res_mm["safety_violations"][0]["error_type"], "AsOfMismatchError")

        # AsOfAssertionError caught as safety violation -> status='failed' even on realistic data
        with tempfile.TemporaryDirectory() as tmp_as:
            paths = _setup_workspace(Path(tmp_as))
            with mock.patch(
                "hr_insight.cut.apply_as_of_cut",
                side_effect=AsOfAssertionError("planted post-as_of leakage"),
            ):
                res_as = run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                )
            self.assertEqual(res_as["status"], "failed")
            self.assertTrue(res_as["halt_release"])
            self.assertEqual(len(res_as["safety_violations"]), 3)
            self.assertEqual(res_as["safety_violations"][0]["error_type"], "AsOfAssertionError")

    def test_cli_entrypoint_end_to_end_and_hash_tamper_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            paths = _setup_workspace(Path(tmp))
            cmd = [
                sys.executable,
                str(EXP_DIR / "harness" / "holdout_run.py"),
                "--model", str(paths["model"]),
                "--hashes", str(paths["hashes"]),
                "--realistic", str(paths["realistic"]),
                "--null", str(paths["null"]),
                "--shift", str(paths["shift"]),
                "--as-of", "2026-04-30",
                "--out", str(paths["out"]),
                "--lock-file", str(paths["lock"]),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            out_json = json.loads(paths["out"].read_text(encoding="utf-8"))
            self.assertEqual(out_json["status"], "passed")
            self.assertTrue(paths["lock"].exists())

            # Second CLI run refused
            proc2 = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(proc2.returncode, 0)

        # CLI hash mismatch returns non-zero
        with tempfile.TemporaryDirectory() as tmp2:
            paths2 = _setup_workspace(Path(tmp2))
            paths2["realistic"].write_bytes(paths2["realistic"].read_bytes() + b"x")
            cmd2 = [
                sys.executable,
                str(EXP_DIR / "harness" / "holdout_run.py"),
                "--model", str(paths2["model"]),
                "--hashes", str(paths2["hashes"]),
                "--realistic", str(paths2["realistic"]),
                "--null", str(paths2["null"]),
                "--shift", str(paths2["shift"]),
                "--as-of", "2026-04-30",
                "--out", str(paths2["out"]),
                "--lock-file", str(paths2["lock"]),
            ]
            proc_bad = subprocess.run(cmd2, capture_output=True, text=True)
            self.assertNotEqual(proc_bad.returncode, 0)
            self.assertFalse(paths2["out"].exists())
            self.assertFalse(paths2["lock"].exists())

    def test_m1_na_strategies_bisection_rate_and_missing_labels_fail_safely(self) -> None:
        from harness.holdout_run import HoldoutVerificationError, run_holdout_evaluation

        model_mod = importlib.import_module("hr_insight.model")

        for strat in ("applicable_normalized", "neutral_imputation"):
            with tempfile.TemporaryDirectory() as tmp:
                m_obj = _make_frozen_model(family="M1", na_strategy=strat, calibration_slope=0.35)
                paths = _setup_workspace(Path(tmp), model_payload=m_obj)
                res = run_holdout_evaluation(
                    model_path=paths["model"],
                    hashes_path=paths["hashes"],
                    realistic_path=paths["realistic"],
                    null_path=paths["null"],
                    shift_path=paths["shift"],
                    as_of="2026-04-30",
                    out_path=paths["out"],
                    lock_path=paths["lock"],
                )
                self.assertEqual(res["status"], "passed")
                self.assertEqual(res["realistic"]["na_strategy"], strat)
                # Verify bisection intercept matches observed voluntary rate within tolerance
                obs_rate = res["realistic"]["observed_voluntary_rate"]
                self.assertAlmostEqual(
                    obs_rate,
                    res["realistic"]["n_pos"] / res["realistic"]["n_scored"],
                    places=9,
                )
                self.assertTrue(0.0 < obs_rate < 1.0)
                self.assertLess(res["realistic"]["brier_score"], 0.25)
                self.assertGreater(res["realistic"]["brier_skill_score"], 0.0)
                self.assertTrue(callable(model_mod.solve_bisection_intercept))

        # Missing frozen model file fails cleanly without creating lock
        with tempfile.TemporaryDirectory() as tmp_missing:
            paths_m = _setup_workspace(Path(tmp_missing))
            paths_m["model"].unlink()
            with self.assertRaises(HoldoutVerificationError):
                run_holdout_evaluation(
                    model_path=paths_m["model"],
                    hashes_path=paths_m["hashes"],
                    realistic_path=paths_m["realistic"],
                    null_path=paths_m["null"],
                    shift_path=paths_m["shift"],
                    as_of="2026-04-30",
                    out_path=paths_m["out"],
                    lock_path=paths_m["lock"],
                )
            self.assertFalse(paths_m["lock"].exists())

    def test_extract_voluntary_outcomes_180d_handles_90d_only_left_flag_convention(self) -> None:
        from harness.holdout_run import _extract_voluntary_outcomes

        labels = [
            {"employee_id": "E1", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "자발적"},
            {"employee_id": "E2", "left": 0, "left_any_90d": 0, "left_any_180d": 1, "left_type": "자발적"},
            {"employee_id": "E3", "left": 0, "left_any_90d": 1, "left_any_180d": 1, "left_type": "비자발적"},
            {"employee_id": "E4", "left": 0, "left_any_90d": 0, "left_any_180d": 1, "left_type": "계약만료"},
            {"employee_id": "E5", "left": 0, "left_any_90d": 0, "left_any_180d": 0, "left_type": None},
        ]
        y180, comp180 = _extract_voluntary_outcomes(["E1", "E2", "E3", "E4", "E5"], labels, 180)
        self.assertEqual(y180, [1, 1, 0, 0, 0])
        self.assertEqual(comp180["voluntary"], 2)
        self.assertEqual(comp180["involuntary"], 1)
        self.assertEqual(comp180["contract_end"], 1)


if __name__ == "__main__":
    unittest.main()
