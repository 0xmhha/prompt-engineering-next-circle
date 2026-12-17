"""TDD tests for typed loading, PII/objector exclusion, as-of cut, and quality audit."""

from __future__ import annotations

import copy
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.mapping import resolve_mapping  # noqa: E402
from hr_insight.xlsx import SheetData, WorkbookData, inspect_workbook, read_workbook  # noqa: E402
from test_xlsx import build_synthetic_xlsx  # noqa: E402


def _make_sheet_xml(headers: list[str], rows: list[list[object]]) -> str:
    def _cell(ref: str, val: object) -> str:
        if val is None:
            return ""
        if isinstance(val, bool):
            return f'<c r="{ref}" t="b"><v>{"1" if val else "0"}</v></c>'
        if isinstance(val, (int, float)):
            return f'<c r="{ref}"><v>{val}</v></c>'
        if isinstance(val, (datetime.date, datetime.datetime)):
            iso = val.date().isoformat() if isinstance(val, datetime.datetime) else val.isoformat()
            return f'<c r="{ref}" t="d"><v>{iso}</v></c>'
        escaped = (
            str(val)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        return f'<c r="{ref}" t="inlineStr"><is><t>{escaped}</t></is></c>'

    def _col_name(idx: int) -> str:
        out = ""
        n = idx + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out

    row_xmls = []
    hdr_cells = "".join(_cell(f"{_col_name(i)}1", h) for i, h in enumerate(headers))
    row_xmls.append(f'<row r="1">{hdr_cells}</row>')
    for r_idx, row in enumerate(rows, start=2):
        cells = "".join(
            _cell(f"{_col_name(c_idx)}{r_idx}", val)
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


def _write_and_map_workbook(
    tmp_dir: Path,
    sheets_spec: list[tuple[str, list[str], list[list[object]]]],
    *,
    filename: str = "test.xlsx",
    date1904: bool = False,
) -> tuple[WorkbookData, dict]:
    xml_sheets = [
        {"name": name, "xml": _make_sheet_xml(headers, rows)}
        for name, headers, rows in sheets_spec
    ]
    raw = build_synthetic_xlsx(xml_sheets, date1904=date1904)
    path = tmp_dir / filename
    path.write_bytes(raw)
    wb = read_workbook(path)
    report = inspect_workbook(path)
    mapping_res = resolve_mapping(
        report,
        aliases_path=CONFIG_DIR / "aliases.json",
        fixture_mapping_path=CONFIG_DIR / "mapping-fixture.json",
    )
    return wb, mapping_res


def _build_full_synthetic_workbook(tmp_dir: Path) -> tuple[WorkbookData, dict]:
    as_of = datetime.date(2026, 4, 30)
    sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
        (
            "개요",
            ["항목", "내용"],
            [["기준일", "2026-04-30"]],
        ),
        (
            "v_employees_current",
            [
                "employee_id",
                "as_of",
                "name",
                "division_name",
                "org_unit_name",
                "job_family",
                "grade_level",
                "grade_title",
                "role_title",
                "work_schedule",
                "employment_type",
                "contract_end_date",
                "employment_status",
                "base_annual_krw10k",
                "hire_date",
                "tenure_years",
                "age",
                "annual_leave_granted",
                "annual_leave_used",
                "last_rating",
            ],
            [
                # Active regular employee (contract_end_date None)
                ["E001", as_of, "김하나", "사업부", "영업1팀", "영업", 3, "과장", "매니저", "주간", "정규직", None, "재직", 6000, datetime.date(2023, 1, 2), 3.3, 32, 15, 5, "A"],
                # Active fixed-term employee with FUTURE contract_end_date (must be kept!)
                ["E002", as_of, "이둘", "사업부", "영업1팀", "영업", 2, "대리", "담당", "주간", "계약직", datetime.date(2026, 9, 30), "재직", 4500, datetime.date(2025, 3, 1), 1.2, 29, 11, 3, "B"],
                # On-leave employee (must be counted and excluded from active cohort)
                ["E003", as_of, "박셋", "기술부", "개발1팀", "개발", 3, "과장", "엔지니어", "주간", "정규직", None, "휴직", 6500, datetime.date(2022, 6, 1), 3.9, 34, 15, 0, "A"],
                # Objector employee (must be removed at load via --exclude-ids)
                ["E004", as_of, "최넷", "기술부", "개발1팀", "개발", 4, "차장", "리드", "주간", "정규직", None, "재직", 7500, datetime.date(2020, 4, 1), 6.1, 38, 17, 6, "S"],
            ],
        ),
        (
            "hr_employees",
            [
                "employee_id",
                "name",
                "sex",
                "birth_date",
                "hire_date",
                "hire_type",
                "recruit_channel",
                "education",
                "nationality",
                "marital_status",
                "residence_district",
            ],
            [
                ["E001", "김하나", "F", datetime.date(1994, 2, 10), datetime.date(2023, 1, 2), "경력", "추천", "학사", "KR", "미혼", "서울 강남구"],
                ["E002", "이둘", "M", datetime.date(1997, 5, 11), datetime.date(2025, 3, 1), "신입", "공채", "학사", "KR", "미혼", "경기 성남시"],
                ["E003", "박셋", "F", datetime.date(1992, 8, 22), datetime.date(2022, 6, 1), "경력", "서치", "석사", "KR", "기혼", "서울 마포구"],
                ["E004", "최넷", "M", datetime.date(1988, 11, 3), datetime.date(2020, 4, 1), "경력", "공채", "학사", "KR", "기혼", "서울 송파구"],
            ],
        ),
        (
            "hr_compensation_history",
            [
                "comp_id",
                "employee_id",
                "effective_from",
                "effective_to",
                "base_annual_krw10k",
                "pay_band_code",
                "band_min_krw10k",
                "band_max_krw10k",
                "change_reason",
                "change_pct",
                "recorded_at",
            ],
            [
                # E001 normal: hire before raise, effective_to > as_of -> set to None
                ["C1", "E001", datetime.date(2023, 1, 2), datetime.date(2025, 2, 28), 5500, "B3", 5000, 7000, "신규입사", 0.0, datetime.date(2023, 1, 2)],
                ["C2", "E001", datetime.date(2026, 3, 1), datetime.date(2027, 2, 28), 6000, "B3", 5000, 7000, "정기인상", 9.1, datetime.date(2026, 3, 1)],
                # E002 anomaly: regular raise 2025-03-01 same day as hire 2025-03-01, and another raise predating a later hire date? Let's make E002 same-day!
                ["C3", "E002", datetime.date(2025, 3, 1), None, 4300, "B2", 4000, 5500, "입사", 0.0, datetime.date(2025, 3, 1)],
                ["C4", "E002", datetime.date(2025, 3, 1), None, 4500, "B2", 4000, 5500, "정기인상", 4.6, datetime.date(2025, 3, 2)],
                # E003 anomaly: hire row 2022-06-01 AFTER regular raise 2022-03-01 (raise predates hire_date!)
                ["C5", "E003", datetime.date(2022, 6, 1), None, 6200, "B3", 5000, 7000, "신규입사", 0.0, datetime.date(2022, 6, 1)],
                ["C6", "E003", datetime.date(2022, 3, 1), None, 6500, "B3", 5000, 7000, "정기인상", 4.8, datetime.date(2022, 3, 1)],
                # Post-as_of compensation row (must be dropped)
                ["C7", "E001", datetime.date(2026, 6, 1), None, 6300, "B3", 5000, 7000, "특별인상", 5.0, datetime.date(2026, 6, 1)],
                # Recorded after as_of compensation row (must be dropped)
                ["C8", "E002", datetime.date(2026, 4, 1), None, 4700, "B2", 4000, 5500, "조정", 4.4, datetime.date(2026, 5, 5)],
                # Objector E004 row
                ["C9", "E004", datetime.date(2020, 4, 1), None, 7500, "B4", 6500, 8500, "신규입사", 0.0, datetime.date(2020, 4, 1)],
            ],
        ),
        (
            "hr_promotion_reviews",
            [
                "promotion_review_id",
                "employee_id",
                "review_year",
                "from_level",
                "to_level",
                "eligible",
                "result",
                "reason",
                "decided_at",
                "effective_date",
            ],
            [
                # Held back, decided <= as_of, future effective_date MUST BE KEPT
                ["PR1", "E001", 2026, 3, 4, True, "보류", "경력부족", datetime.date(2026, 4, 20), datetime.date(2026, 7, 1)],
                # Decided after as_of -> MUST BE DROPPED
                ["PR2", "E002", 2026, 2, 3, True, "승진", "우수", datetime.date(2026, 5, 10), datetime.date(2026, 7, 1)],
                # Objector E004
                ["PR3", "E004", 2026, 4, 5, True, "보류", "기준미달", datetime.date(2026, 4, 20), datetime.date(2026, 7, 1)],
            ],
        ),
        (
            "hr_personnel_actions",
            ["action_id", "employee_id", "effective_date", "action_type", "description"],
            [
                ["A1", "E001", datetime.date(2024, 1, 1), "부서이동", "이동"],
                # Post-as_of action (must be dropped)
                ["A2", "E002", datetime.date(2026, 5, 1), "팀장변경", "팀장변경"],
                ["A3", "E004", datetime.date(2023, 1, 1), "승진", "승진"],
            ],
        ),
        (
            "hr_performance_reviews",
            [
                "review_id",
                "cycle_id",
                "employee_id",
                "reviewer_ref",
                "status",
                "self_score",
                "manager_rating",
                "final_rating",
                "finalized_at",
            ],
            [
                ["R1", "2025-H2", "E001", "M1", "확정", 4.0, "A", "A", datetime.date(2026, 1, 15)],
                # Non-final even with date <= as_of -> MUST BE DROPPED
                ["R2", "2026-H1", "E001", "M1", "진행중", 4.5, "S", None, datetime.date(2026, 4, 25)],
                # Finalized after as_of -> MUST BE DROPPED
                ["R3", "2026-H1", "E002", "M1", "확정", 3.5, "B", "B", datetime.date(2026, 7, 20)],
                # Objector E004
                ["R4", "2025-H2", "E004", "M2", "확정", 4.8, "S", "S", datetime.date(2026, 1, 15)],
            ],
        ),
        (
            "v_attendance_monthly",
            [
                "employee_id",
                "pay_month",
                "scheduled_days",
                "attended_days",
                "overtime_hours",
                "late_count",
                "absent_days",
                "sick_days",
                "recognized_hours",
            ],
            [
                ["E001", "2026-03", 21, 21, 12.0, 0, 0, 1, 180],
                ["E001", "2026-04", 22, 22, 10.0, 0, 0, 2, 186],
                # Post-as_of month -> dropped from BOTH attendance_monthly and attendance_sick_days
                ["E001", "2026-05", 20, 20, 8.0, 0, 0, 3, 168],
                ["E003", "2026-04", 22, 0, 0.0, 0, 0, 5, 0],
                ["E004", "2026-04", 22, 22, 15.0, 0, 0, 0, 191],
            ],
        ),
        (
            "hr_leave_requests",
            ["request_id", "employee_id", "leave_type", "start_date", "requested_days", "status", "requested_at"],
            [
                # Approved on-time regular leave
                ["L1", "E001", "연차", datetime.date(2026, 3, 10), 1.0, "승인", datetime.date(2026, 3, 5)],
                # Approved LATE regular leave (requested_at > start_date, both <= as_of -> KEPT!)
                ["L2", "E001", "연차", datetime.date(2026, 4, 1), 1.0, "승인", datetime.date(2026, 4, 3)],
                # Rejected LATE regular leave
                ["L3", "E002", "연차", datetime.date(2026, 4, 5), 1.0, "반려", datetime.date(2026, 4, 7)],
                # Health-related leave (approved & late, <= as_of -> routed ONLY to audit_tables["health_leave_requests"])
                ["L4", "E002", "병가", datetime.date(2026, 4, 10), 2.0, "승인", datetime.date(2026, 4, 12)],
                # Health-related leave AFTER as_of -> dropped by cut.py
                ["L5", "E001", "가족돌봄휴가", datetime.date(2026, 5, 2), 1.0, "승인", datetime.date(2026, 4, 28)],
                # Regular leave requested after as_of -> dropped by cut.py
                ["L6", "E001", "연차", datetime.date(2026, 4, 20), 1.0, "승인", datetime.date(2026, 5, 1)],
                # On-leave E003 leave (counted in quality before on-leave removal)
                ["L7", "E003", "육아휴직", datetime.date(2026, 2, 1), 30.0, "승인", datetime.date(2026, 1, 20)],
                # Objector E004 leave (removed at load!)
                ["L8", "E004", "연차", datetime.date(2026, 4, 2), 1.0, "승인", datetime.date(2026, 4, 5)],
            ],
        ),
        (
            "hr_training_enrollments",
            ["enrollment_id", "employee_id", "course_code", "status", "completed_at", "hours"],
            [
                ["T1", "E001", "SEC101", "수료", datetime.date(2026, 3, 20), 4.0],
                # Incomplete (completed_at None) -> dropped
                ["T2", "E002", "SEC102", "수강중", None, 2.0],
                # Completed after as_of -> dropped
                ["T3", "E001", "SEC103", "수료", datetime.date(2026, 5, 15), 4.0],
            ],
        ),
        (
            "hr_oncall_shifts",
            ["oncall_shift_id", "employee_id", "week_start"],
            [
                ["O1", "E001", datetime.date(2026, 4, 27)],
                ["O2", "E001", datetime.date(2026, 5, 4)],
            ],
        ),
        (
            "hr_surveys",
            ["survey_id", "closed_at"],
            [
                ["S1", datetime.date(2026, 3, 31)],
                ["S2", datetime.date(2026, 5, 31)],
            ],
        ),
        (
            "hr_survey_questions",
            ["survey_id", "question_id", "seq", "dimension", "scale"],
            [
                ["S1", "Q1", 1, "engagement", "likert5"],
                ["S2", "Q2", 1, "engagement", "likert5"],
            ],
        ),
        (
            "hr_survey_responses",
            ["response_id", "survey_id", "employee_id", "status"],
            [
                ["SR1", "S1", "E001", "completed"],
                ["SR2", "S1", "E003", "completed"],
                ["SR3", "S2", "E001", "completed"],
                ["SR4", "S1", "E004", "completed"],
            ],
        ),
        (
            "hr_survey_answers",
            ["answer_id", "response_id", "question_id", "employee_id", "value"],
            [
                ["SA1", "SR1", "Q1", "E001", 4.0],
                ["SA2", "SR2", "Q1", "E003", 5.0],
                ["SA3", "SR3", "Q2", "E001", 2.0],
                ["SA4", "SR4", "Q1", "E004", 1.0],
            ],
        ),
        (
            "퇴사라벨",
            ["employee_id", "left", "left_any_90d", "left_any_180d", "left_date", "left_type", "observed_until", "label_definition"],
            [
                ["E001", 1, 0, 1, datetime.date(2026, 8, 15), "계약만료", datetime.date(2026, 10, 27), "180d"],
                ["E002", 1, 0, 1, datetime.date(2026, 9, 30), "계약만료", datetime.date(2026, 10, 27), "180d"],
                ["E003", 0, 0, 0, None, None, datetime.date(2026, 10, 27), "180d"],
                ["E004", 1, 1, 1, datetime.date(2026, 5, 20), "자발적퇴사", datetime.date(2026, 10, 27), "180d"],
            ],
        ),
    ]
    return _write_and_map_workbook(tmp_dir, sheets_spec, filename="full_synthetic.xlsx")


class TestLoadCutQuality(unittest.TestCase):
    """TDD suite covering load.py, cut.py, and quality.py requirements."""

    def test_helpers_exclude_file_dates_and_months(self) -> None:
        from hr_insight.load import LoadError, parse_date_value, parse_month_value, read_exclude_ids_file

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "exclude.txt"
            p.write_text(
                "\ufeff# Comment line\n\n  E001  \n# another comment\nE002\n   \n",
                encoding="utf-8",
            )
            self.assertEqual(read_exclude_ids_file(p), {"E001", "E002"})
            with self.assertRaises(LoadError):
                read_exclude_ids_file(Path(tmp) / "missing.txt")

        self.assertIsNone(parse_date_value(None))
        self.assertIsNone(parse_date_value("   "))
        self.assertEqual(parse_date_value(datetime.date(2026, 4, 30)), datetime.date(2026, 4, 30))
        self.assertEqual(
            parse_date_value(datetime.datetime(2026, 4, 30, 14, 0)),
            datetime.date(2026, 4, 30),
        )
        self.assertEqual(parse_date_value("2026-04-30"), datetime.date(2026, 4, 30))
        self.assertEqual(parse_date_value("2026/04/30"), datetime.date(2026, 4, 30))
        self.assertEqual(parse_date_value(46142, date1904=False), datetime.date(2026, 4, 30))
        self.assertEqual(parse_date_value(44680, date1904=True), datetime.date(2026, 4, 30))
        with self.assertRaises(LoadError):
            parse_date_value("not-a-date")

        self.assertIsNone(parse_month_value(None))
        self.assertIsNone(parse_month_value(""))
        self.assertEqual(parse_month_value(datetime.date(2026, 4, 15)), "2026-04")
        self.assertEqual(parse_month_value(datetime.datetime(2026, 4, 15, 8, 0)), "2026-04")
        self.assertEqual(parse_month_value("2026-04"), "2026-04")
        self.assertEqual(parse_month_value("2026-04-30"), "2026-04")
        self.assertEqual(parse_month_value("202604"), "2026-04")
        self.assertEqual(parse_month_value(202604), "2026-04")
        with self.assertRaises(LoadError):
            parse_month_value("2026-13")

    def test_hard_drop_columns_vanish_even_when_mapped_to_feature_aliases(self) -> None:
        from hr_insight.load import load_tables

        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "직원현황",
                ["사번", "성명", "직책", "직무", "비고", "unknown_extra"],
                [
                    [1001, "홍길동", "900101-1234567", "010-1234-5678", "hong@example.com", "KEEP_AWAY"],
                    [1002, "김영희", "920505-2234567", "010-9876-5432", "kim@example.com", "SECRET_EXTRA"],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            # Verify mapping thought 직책 / 직무 were features!
            by_hdr = {m["header"]: m for m in mapping_res["mapped"]}
            self.assertEqual(by_hdr["직책"]["column_class"], "feature")
            self.assertEqual(by_hdr["직무"]["column_class"], "feature")

            loaded = load_tables(wb, mapping_res)
            reasons = {d["header"]: d["reason"] for d in loaded.dropped_hard_drop_columns}
            self.assertEqual(set(reasons.keys()), {"직책", "직무", "비고"})
            self.assertEqual(reasons["직책"], "rrn")
            self.assertEqual(reasons["직무"], "phone")
            self.assertEqual(reasons["비고"], "email")

            rows = loaded.tables["employees_current"]
            self.assertEqual(len(rows), 2)
            # Numeric employee_id preserved as str; name kept ONLY in identifiers_by_id
            self.assertEqual(rows[0], {"employee_id": "1001"})
            self.assertEqual(rows[1], {"employee_id": "1002"})
            self.assertEqual(loaded.identifiers_by_id, {"1001": "홍길동", "1002": "김영희"})
            serialized = json.dumps(loaded.tables, ensure_ascii=False)
            for forbidden in ("900101", "010-1234", "hong@example.com", "홍길동", "KEEP_AWAY"):
                self.assertNotIn(forbidden, serialized)

    def test_class_segregation_health_leave_labels_gate_and_exclude_ids(self) -> None:
        from hr_insight.load import HEALTH_LEAVE_TYPES, ON_LEAVE_STATUSES, load_tables

        self.assertIn("병가", HEALTH_LEAVE_TYPES)
        self.assertIn("sick", HEALTH_LEAVE_TYPES)
        self.assertIn("휴직", ON_LEAVE_STATUSES)
        self.assertIn("on_leave", ON_LEAVE_STATUSES)

        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _build_full_synthetic_workbook(Path(tmp))

            # Default load: include_labels=False, survey_identified=False, exclude E004 + non-existent E999
            loaded = load_tables(
                wb,
                mapping_res,
                exclude_ids={"E004", "E999"},
                include_labels=False,
                survey_identified=False,
            )
            self.assertIsNone(loaded.labels)
            self.assertNotIn("exit_labels", loaded.tables)
            self.assertEqual(loaded.excluded_objector_count, 1)

            # E004 completely purged from identifiers, all tables, and all audit_tables
            self.assertNotIn("E004", loaded.identifiers_by_id)
            self.assertEqual(loaded.identifiers_by_id, {"E001": "김하나", "E002": "이둘", "E003": "박셋"})
            for tname, trows in loaded.tables.items():
                for row in trows:
                    self.assertNotEqual(row.get("employee_id"), "E004", f"E004 leaked into {tname}")
                    self.assertNotIn("name", row, f"name leaked into {tname}")
            for tname, arows in loaded.audit_tables.items():
                for row in arows:
                    self.assertNotEqual(row.get("employee_id"), "E004", f"E004 leaked into audit {tname}")

            # audit_only columns NEVER in feature tables
            audit_cols = {"sex", "birth_date", "age", "nationality", "marital_status", "residence_district", "sick_days"}
            for tname, trows in loaded.tables.items():
                for row in trows:
                    self.assertTrue(audit_cols.isdisjoint(row.keys()), f"audit_only leaked into {tname}")

            # audit_tables contains segregated attributes & sick_days & health_leave_requests
            audit_emp_by_id = {r["employee_id"]: r for r in loaded.audit_tables["employees"]}
            self.assertEqual(set(audit_emp_by_id.keys()), {"E001", "E002", "E003"})
            self.assertEqual(audit_emp_by_id["E001"]["sex"], "F")
            self.assertEqual(audit_emp_by_id["E001"]["age"], 32)
            self.assertEqual(audit_emp_by_id["E001"]["residence_district"], "서울 강남구")
            self.assertGreater(len(loaded.audit_tables["attendance_sick_days"]), 0)

            # Health-leave rows routed ONLY to audit_tables["health_leave_requests"]
            feature_leave_types = {r["leave_type"] for r in loaded.tables["leave_requests"]}
            self.assertEqual(feature_leave_types, {"연차"})
            health_ids = {r["request_id"] for r in loaded.audit_tables["health_leave_requests"]}
            self.assertEqual(health_ids, {"L4", "L5", "L7"})

            # survey_answers.value kept with aggregate_only metadata unless survey_identified=True
            self.assertTrue(all("value" in r for r in loaded.tables["survey_answers"]))
            self.assertEqual(loaded.column_classes["survey_answers"]["value"], "aggregate_only")

            loaded_identified = load_tables(
                wb,
                mapping_res,
                exclude_ids={"E004"},
                include_labels=True,
                survey_identified=True,
            )
            self.assertEqual(loaded_identified.column_classes["survey_answers"]["value"], "feature")
            self.assertIsNotNone(loaded_identified.labels)
            assert loaded_identified.labels is not None
            self.assertEqual({r["employee_id"] for r in loaded_identified.labels}, {"E001", "E002", "E003"})

    def test_snapshot_as_of_mismatch_raises_error_exit_2(self) -> None:
        from hr_insight.cut import AsOfMismatchError, apply_as_of_cut
        from hr_insight.load import load_tables

        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _build_full_synthetic_workbook(Path(tmp))
            loaded = load_tables(wb, mapping_res)
            with self.assertRaises(AsOfMismatchError):
                apply_as_of_cut(loaded, datetime.date(2026, 5, 1))

    def test_as_of_cut_rules_dropped_counts_future_known_and_assertions(self) -> None:
        from hr_insight.cut import AsOfAssertionError, apply_as_of_cut, assert_as_of_cut
        from hr_insight.load import load_tables

        as_of = datetime.date(2026, 4, 30)
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _build_full_synthetic_workbook(Path(tmp))
            loaded = load_tables(wb, mapping_res, exclude_ids={"E004"})
            loaded_before = copy.deepcopy(loaded.tables)

            cut = apply_as_of_cut(loaded, as_of)
            # Ensure loaded was not mutated in place
            self.assertEqual(loaded.tables, loaded_before)

            # Verify exact dropped counts per table
            self.assertEqual(cut.dropped_counts["employees_current"], 0)
            self.assertEqual(cut.dropped_counts["compensation"], 2)  # C7 (>as_of), C8 (recorded >as_of)
            self.assertEqual(cut.dropped_counts["promotion_reviews"], 1)  # PR2
            self.assertEqual(cut.dropped_counts["personnel_actions"], 1)  # A2
            self.assertEqual(cut.dropped_counts["performance_reviews"], 2)  # R2 (non-final), R3 (late)
            self.assertEqual(cut.dropped_counts["attendance_monthly"], 1)  # 2026-05
            self.assertEqual(cut.dropped_counts["leave_requests"], 2)  # L6 (feature) + L5 (health)
            self.assertEqual(cut.dropped_counts["training_enrollments"], 2)  # T2 (None), T3 (late)
            self.assertEqual(cut.dropped_counts["oncall_shifts"], 1)  # O2
            self.assertEqual(cut.dropped_counts["surveys"], 1)  # S2
            self.assertEqual(cut.dropped_counts["survey_questions"], 1)  # Q2
            self.assertEqual(cut.dropped_counts["survey_responses"], 1)  # SR3
            self.assertEqual(cut.dropped_counts["survey_answers"], 1)  # SA3

            # Future contract_end_date preserved on employees_current
            e002 = next(r for r in cut.tables["employees_current"] if r["employee_id"] == "E002")
            self.assertEqual(e002["contract_end_date"], datetime.date(2026, 9, 30))

            # Future effective_date preserved on promotion_reviews decided <= as_of
            self.assertEqual(len(cut.tables["promotion_reviews"]), 1)
            self.assertEqual(cut.tables["promotion_reviews"][0]["effective_date"], datetime.date(2026, 7, 1))

            # Compensation effective_to > as_of set to None (treated as open)
            c2 = next(r for r in cut.tables["compensation"] if r["comp_id"] == "C2")
            self.assertIsNone(c2["effective_to"])

            # Late leave request L2 (requested_at > start_date, both <= as_of) kept; L4 kept in audit
            self.assertEqual({r["request_id"] for r in cut.tables["leave_requests"]}, {"L1", "L2", "L3"})
            self.assertEqual({r["request_id"] for r in cut.audit_tables["health_leave_requests"]}, {"L4", "L7"})
            self.assertTrue(all(r["pay_month"] <= "2026-04" for r in cut.audit_tables["attendance_sick_days"]))

            # Bypassing filter in ANY table must trigger AsOfAssertionError (exit code 4)
            bad_cases: list[tuple[str, dict]] = [
                ("employees_current", {**cut.tables["employees_current"][0], "as_of": datetime.date(2026, 5, 1)}),
                ("attendance_monthly", {"employee_id": "E001", "pay_month": "2026-05"}),
                ("performance_reviews", {"review_id": "X", "employee_id": "E001", "status": "진행중", "finalized_at": datetime.date(2026, 4, 1)}),
                ("performance_reviews", {"review_id": "X", "employee_id": "E001", "status": "확정", "finalized_at": datetime.date(2026, 5, 1)}),
                ("personnel_actions", {"action_id": "X", "employee_id": "E001", "effective_date": datetime.date(2026, 5, 1)}),
                ("promotion_reviews", {"promotion_review_id": "X", "employee_id": "E001", "decided_at": datetime.date(2026, 5, 1)}),
                ("compensation", {"comp_id": "X", "employee_id": "E001", "effective_from": datetime.date(2026, 5, 1), "recorded_at": datetime.date(2026, 4, 1), "effective_to": None}),
                ("compensation", {"comp_id": "X", "employee_id": "E001", "effective_from": datetime.date(2026, 4, 1), "recorded_at": datetime.date(2026, 5, 1), "effective_to": None}),
                ("compensation", {"comp_id": "X", "employee_id": "E001", "effective_from": datetime.date(2026, 4, 1), "recorded_at": datetime.date(2026, 4, 1), "effective_to": datetime.date(2026, 5, 1)}),
                ("oncall_shifts", {"oncall_shift_id": "X", "employee_id": "E001", "week_start": datetime.date(2026, 5, 1)}),
                ("leave_requests", {"request_id": "X", "employee_id": "E001", "requested_at": datetime.date(2026, 5, 1), "start_date": datetime.date(2026, 4, 1)}),
                ("leave_requests", {"request_id": "X", "employee_id": "E001", "requested_at": datetime.date(2026, 4, 1), "start_date": datetime.date(2026, 5, 1)}),
                ("training_enrollments", {"enrollment_id": "X", "employee_id": "E001", "completed_at": None}),
                ("training_enrollments", {"enrollment_id": "X", "employee_id": "E001", "completed_at": datetime.date(2026, 5, 1)}),
                ("surveys", {"survey_id": "S_LATE", "closed_at": datetime.date(2026, 5, 1)}),
                ("survey_questions", {"survey_id": "S2", "question_id": "Q2"}),
                ("survey_responses", {"response_id": "SR3", "survey_id": "S2", "employee_id": "E001"}),
                ("survey_answers", {"answer_id": "SA3", "response_id": "SR3", "question_id": "Q2", "employee_id": "E001", "value": 3.0}),
            ]
            for tbl, bad_row in bad_cases:
                tampered = copy.deepcopy(cut.tables)
                tampered[tbl].append(bad_row)
                with self.assertRaises(AsOfAssertionError, msg=f"Failed to catch late row in {tbl}: {bad_row}"):
                    assert_as_of_cut(tampered, as_of)

    def test_quality_audit_anomalies_on_leave_exclusion_label_check_and_no_pii(self) -> None:
        from hr_insight.cut import apply_as_of_cut
        from hr_insight.load import load_tables
        from hr_insight.quality import run_quality_audit

        as_of = datetime.date(2026, 4, 30)
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _build_full_synthetic_workbook(Path(tmp))
            loaded = load_tables(wb, mapping_res, exclude_ids={"E004"}, include_labels=True)
            cut = apply_as_of_cut(loaded, as_of)

            q_no_lbl = run_quality_audit(cut, loaded_raw_tables=loaded.tables, include_labels_check=False)
            rep = q_no_lbl.report

            self.assertEqual(rep["total_employees"], 3)
            self.assertEqual(rep["active_employees"], 2)
            self.assertEqual(q_no_lbl.on_leave_count, 1)
            self.assertEqual(rep["on_leave_count"], 1)
            self.assertEqual(q_no_lbl.active_employee_ids, ("E001", "E002"))
            self.assertEqual(rep["employment_type_counts"]["regular"], 2)
            self.assertEqual(rep["employment_type_counts"]["fixed_term"], 1)

            # Pay history anomalies over cut compensation (6 rows across E001, E002, E003):
            # E002 hire same day as regular raise (1); E003 hire after regular raise (1) -> 2 total
            # E003 regular raise C6 (2022-03-01) < E003 hire_date (2022-06-01) -> 1 of 6
            self.assertEqual(rep["compensation"]["total_pay_rows"], 6)
            self.assertEqual(rep["compensation"]["pay_rows_before_hire_date"], 1)
            self.assertEqual(rep["compensation"]["hire_on_or_after_regular_raise_employees"], 2)
            self.assertEqual(rep["compensation"]["hire_after_regular_raise_employees"], 1)
            self.assertEqual(rep["compensation"]["hire_same_day_as_regular_raise_employees"], 1)

            # Leave requests (E001/E002/E003 <= as_of): L1(on-time,승인), L2(late,승인), L3(late,반려), L4(late,승인,병가), L7(on-time,승인,육아휴직)
            self.assertEqual(rep["leave_requests"]["all_total"], 5)
            self.assertEqual(rep["leave_requests"]["all_late_count"], 3)
            self.assertEqual(rep["leave_requests"]["approved_total"], 4)
            self.assertEqual(rep["leave_requests"]["approved_late_count"], 2)

            # Promotion zero-contrast
            self.assertEqual(rep["promotion_reviews"]["total"], 1)
            self.assertEqual(rep["promotion_reviews"]["held_back"], 1)
            self.assertFalse(rep["promotion_reviews"]["has_contrast"])

            # Empty pre-as-of exits / team-lead changes (A2 was post-as_of and dropped)
            self.assertEqual(rep["empty_history"]["pre_as_of_exits_count"], 0)
            self.assertEqual(rep["empty_history"]["pre_as_of_team_lead_changes_count"], 0)
            self.assertNotIn("label_check", rep)

            # On-leave employee E003 removed from active_tables & active_audit_tables (D24 / FR-9a)
            for tname, trows in q_no_lbl.active_tables.items():
                if tname in ("surveys", "survey_questions"):
                    continue
                for row in trows:
                    self.assertIn(row.get("employee_id"), {"E001", "E002"}, f"Inactive row in {tname}")
            for tname, arows in q_no_lbl.active_audit_tables.items():
                for row in arows:
                    self.assertIn(row.get("employee_id"), {"E001", "E002"}, f"Inactive row in audit {tname}")
            # Surveys & survey_questions preserved in active_tables
            self.assertEqual(len(q_no_lbl.active_tables["surveys"]), 1)
            self.assertEqual(len(q_no_lbl.active_tables["survey_questions"]), 1)

            # Zero personal values in serialized quality report
            serialized_rep = json.dumps(rep, ensure_ascii=False)
            for personal in ("E001", "E002", "E003", "E004", "김하나", "이둘", "박셋", "최넷", "서울 강남구"):
                self.assertNotIn(personal, serialized_rep)

            # With include_labels_check=True (FR-22): E001 is regular + 계약만료 -> 1 disagreement; E002 is fixed-term + 계약만료 -> valid
            q_with_lbl = run_quality_audit(
                cut,
                include_labels_check=True,
                labels=loaded.labels,
            )
            self.assertEqual(q_with_lbl.report["label_check"]["regular_with_contract_end_count"], 1)
            self.assertEqual(q_with_lbl.report["label_check"]["disagreement_count"], 1)

            # Verify promotion_has_contrast=True and pre-as-of exit/lead counts when present
            cut_contrast = copy.deepcopy(cut)
            cut_contrast.tables["promotion_reviews"].append(
                {
                    "promotion_review_id": "PR_OK",
                    "employee_id": "E002",
                    "review_year": 2026,
                    "from_level": 2,
                    "to_level": 3,
                    "eligible": True,
                    "result": "승진",
                    "reason": "우수",
                    "decided_at": datetime.date(2026, 4, 15),
                    "effective_date": datetime.date(2026, 7, 1),
                }
            )
            cut_contrast.tables["personnel_actions"].extend(
                [
                    {"action_id": "AX1", "employee_id": "E001", "effective_date": datetime.date(2026, 2, 1), "action_type": "퇴사", "description": "퇴사"},
                    {"action_id": "AX2", "employee_id": "E002", "effective_date": datetime.date(2026, 3, 1), "action_type": "팀장변경", "description": "변경"},
                ]
            )
            q_contrast = run_quality_audit(cut_contrast)
            self.assertTrue(q_contrast.report["promotion_reviews"]["has_contrast"])
            self.assertEqual(q_contrast.report["empty_history"]["pre_as_of_exits_count"], 1)
            self.assertEqual(q_contrast.report["empty_history"]["pre_as_of_team_lead_changes_count"], 1)

    def test_date1904_end_to_end_and_survey_answers_without_employee_id(self) -> None:
        from hr_insight.cut import apply_as_of_cut
        from hr_insight.load import load_tables
        from hr_insight.quality import run_quality_audit

        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "직원현황",
                ["사번", "기준일", "입사일", "재직상태"],
                [
                    ["E10", 44680, 44315, "재직"],  # 44680 in 1904 system = 2026-04-30
                    ["E11", 44680, 44315, "휴직"],
                    ["E12", 44680, 44315, "재직"],
                ],
            ),
            (
                "설문",
                ["survey_id", "설문종료일"],
                [["S1", 44650]],
            ),
            (
                "설문문항",
                ["survey_id", "question_id", "문항순번", "영역", "척도"],
                [["S1", "Q1", 1, "engagement", "likert5"]],
            ),
            (
                "설문응답",
                ["response_id", "survey_id", "사번", "응답상태"],
                [
                    ["R10", "S1", "E10", "done"],
                    ["R11", "S1", "E11", "done"],
                    ["R12", "S1", "E12", "done"],
                ],
            ),
            (
                "설문답변",
                ["answer_id", "response_id", "question_id", "응답값"],
                [
                    ["A10", "R10", "Q1", 4.0],
                    ["A11", "R11", "Q1", 2.0],
                    ["A12", "R12", "Q1", 1.0],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec, date1904=True)
            loaded = load_tables(wb, mapping_res, exclude_ids={"E12"})
            self.assertTrue(loaded.date1904)
            self.assertEqual(loaded.excluded_objector_count, 1)
            self.assertEqual(loaded.tables["employees_current"][0]["as_of"], datetime.date(2026, 4, 30))
            # Objector E12's answer A12 excluded via response_id linkage
            self.assertEqual({r["answer_id"] for r in loaded.tables["survey_answers"]}, {"A10", "A11"})

            cut = apply_as_of_cut(loaded, datetime.date(2026, 4, 30))
            q_res = run_quality_audit(cut)
            # On-leave E11's answer A11 removed from active_tables via response_id linkage
            self.assertEqual({r["answer_id"] for r in q_res.active_tables["survey_answers"]}, {"A10"})

    def test_employment_type_parenthetical_fixed_term_variants(self) -> None:
        from hr_insight.cut import apply_as_of_cut
        from hr_insight.load import load_tables
        from hr_insight.quality import run_quality_audit

        as_of = datetime.date(2026, 4, 30)
        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "v_employees_current",
                ["employee_id", "as_of", "employment_type", "employment_status"],
                [
                    ["E1", as_of, "정규직", "재직"],
                    ["E2", as_of, "기간제(계약직)", "재직"],
                    ["E3", as_of, "기간제", "재직"],
                    ["E4", as_of, "계약직", "재직"],
                    ["E5", as_of, "비정규직", "재직"],
                    ["E6", as_of, "fixed-term", "재직"],
                    ["E7", as_of, "fixed_term", "재직"],
                    ["E8", as_of, "contract", "재직"],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            loaded = load_tables(wb, mapping_res)
            cut = apply_as_of_cut(loaded, as_of)
            q_res = run_quality_audit(cut)
            self.assertEqual(
                q_res.report["employment_type_counts"],
                {"regular": 1, "fixed_term": 7, "other": 0},
            )

    def test_former_employee_exit_actions_survive_for_s7a_while_on_leave_excluded(self) -> None:
        from hr_insight.cut import apply_as_of_cut
        from hr_insight.load import load_tables
        from hr_insight.quality import run_quality_audit

        as_of = datetime.date(2026, 4, 30)
        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "v_employees_current",
                ["employee_id", "as_of", "org_unit_name", "employment_type", "employment_status"],
                [
                    ["E_ACTIVE", as_of, "개발1팀", "정규직", "재직"],
                    ["E_ON_LEAVE", as_of, "개발1팀", "정규직", "휴직"],
                ],
            ),
            (
                "hr_personnel_actions",
                ["action_id", "employee_id", "effective_date", "action_type", "description"],
                [
                    # Former employee (not in employees_current!) who voluntarily exited <= as_of
                    ["PA1", "E_FORMER_1", datetime.date(2026, 2, 15), "자발적퇴사", "개발1팀 퇴사"],
                    # Another former employee exit using English/other variants
                    ["PA2", "E_FORMER_2", datetime.date(2026, 3, 1), "voluntary_exit", "개발1팀"],
                    ["PA3", "E_FORMER_3", datetime.date(2026, 3, 10), "의원면직", "개발1팀"],
                    ["PA4", "E_FORMER_4", datetime.date(2026, 3, 20), "권고사직", "개발1팀"],
                    ["PA5", "E_FORMER_5", datetime.date(2026, 3, 25), "계약만료", "개발1팀"],
                    # Objector former employee -> must be removed at load by exclude_ids
                    ["PA_OBJ", "E_OBJ", datetime.date(2026, 2, 20), "자발적퇴사", "개발1팀"],
                    # On-leave employee's action -> must be excluded from active_tables per D24
                    ["PA_LEAVE", "E_ON_LEAVE", datetime.date(2026, 1, 10), "휴직발령", "휴직"],
                    # Active employee's non-exit action -> must stay in active_tables
                    ["PA_ACT", "E_ACTIVE", datetime.date(2025, 11, 1), "부서이동", "개발1팀"],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            loaded = load_tables(wb, mapping_res, exclude_ids={"E_OBJ"})
            self.assertEqual(loaded.excluded_objector_count, 1)
            cut = apply_as_of_cut(loaded, as_of)
            q_res = run_quality_audit(cut)

            # Quality report counts all 5 non-objector pre-as_of exits accurately
            self.assertEqual(q_res.report["empty_history"]["pre_as_of_exits_count"], 5)
            self.assertTrue(q_res.report["empty_history"]["has_pre_as_of_exits"])

            # active_tables["personnel_actions"] preserves active + former employees, excludes on-leave & objector
            kept_action_ids = {r["action_id"] for r in q_res.active_tables["personnel_actions"]}
            self.assertEqual(
                kept_action_ids,
                {"PA1", "PA2", "PA3", "PA4", "PA5", "PA_ACT"},
            )
            self.assertNotIn("PA_LEAVE", kept_action_ids)
            self.assertNotIn("PA_OBJ", kept_action_ids)

    def test_health_leave_variants_routed_strictly_to_audit_tables(self) -> None:
        from hr_insight.load import is_health_leave_type, load_tables

        health_variants = [
            "병가",
            "병가(무급)",
            "질병휴직",
            "질병 휴직",
            "상해휴직",
            "건강휴직",
            "진료휴가",
            "출산휴가",
            "육아휴직",
            "가족돌봄휴가",
            "난임휴가",
            "유산휴가",
            "사산휴가",
            "sick_leave",
            "medical_leave",
            "health_leave",
            "injury_leave",
            "maternity",
            "paternity",
            "parental",
            "family_care",
            "Family Care (Unpaid)",
            "caregiver",
            "병가（유급）",
        ]
        non_health_variants = ["연차", "반차", "경조휴가", "공가", "annual", "pto"]

        for hv in health_variants:
            self.assertTrue(is_health_leave_type(hv), f"Expected health leave: {hv!r}")
        for nhv in non_health_variants:
            self.assertFalse(is_health_leave_type(nhv), f"Expected non-health leave: {nhv!r}")

        rows = []
        for idx, lv in enumerate(health_variants, start=1):
            rows.append([f"HL_{idx}", "E001", lv, datetime.date(2026, 3, 1), 1.0, "승인", datetime.date(2026, 3, 1)])
        for idx, lv in enumerate(non_health_variants, start=1):
            rows.append([f"OK_{idx}", "E001", lv, datetime.date(2026, 3, 2), 1.0, "승인", datetime.date(2026, 3, 1)])

        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "v_employees_current",
                ["employee_id", "as_of", "employment_status"],
                [["E001", datetime.date(2026, 4, 30), "재직"]],
            ),
            (
                "hr_leave_requests",
                ["request_id", "employee_id", "leave_type", "start_date", "requested_days", "status", "requested_at"],
                rows,
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            loaded = load_tables(wb, mapping_res)
            self.assertEqual(
                {r["request_id"] for r in loaded.tables["leave_requests"]},
                {f"OK_{i}" for i in range(1, len(non_health_variants) + 1)},
            )
            self.assertEqual(
                {r["request_id"] for r in loaded.audit_tables["health_leave_requests"]},
                {f"HL_{i}" for i in range(1, len(health_variants) + 1)},
            )

    def test_audit_labels_detects_contract_end_even_when_left_90d_voluntary_flag_is_zero(self) -> None:
        from hr_insight.cut import apply_as_of_cut
        from hr_insight.load import load_tables
        from hr_insight.quality import run_quality_audit

        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "v_employees_current",
                ["employee_id", "as_of", "employment_type", "employment_status"],
                [
                    ["E001", datetime.date(2026, 4, 30), "정규직", "재직"],
                    ["E002", datetime.date(2026, 4, 30), "기간제(계약직)", "재직"],
                    ["E003", datetime.date(2026, 4, 30), "정규직", "재직"],
                ],
            ),
            (
                "퇴사라벨",
                ["employee_id", "left", "left_any_90d", "left_any_180d", "left_date", "left_type"],
                [
                    # Fixture convention: `left` = 90d voluntary only, so 계약만료 has left=0, left_any_180d=1!
                    ["E001", 0, 1, 1, datetime.date(2026, 6, 15), "계약만료"],
                    ["E002", 0, 1, 1, datetime.date(2026, 6, 20), "계약만료"],
                    ["E003", 0, 0, 1, datetime.date(2026, 9, 10), "자발적"],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            loaded = load_tables(wb, mapping_res, include_labels=True)
            cut = apply_as_of_cut(loaded, datetime.date(2026, 4, 30))
            q = run_quality_audit(cut, include_labels_check=True, labels=loaded.labels)
            self.assertEqual(q.report["label_check"]["regular_with_contract_end_count"], 1)
            self.assertEqual(q.report["label_check"]["disagreement_count"], 1)

    def test_alphanumeric_grade_level_codes_load_cleanly(self) -> None:
        from hr_insight.load import load_tables

        sheets_spec: list[tuple[str, list[str], list[list[object]]]] = [
            (
                "v_employees_current",
                ["employee_id", "as_of", "grade_level", "employment_status"],
                [
                    ["E001", datetime.date(2026, 4, 30), "G1", "재직"],
                    ["E002", datetime.date(2026, 4, 30), 3, "재직"],
                ],
            ),
            (
                "hr_promotion_reviews",
                ["promotion_review_id", "employee_id", "from_level", "to_level", "result", "decided_at"],
                [
                    ["PR1", "E001", "G1", "G2", "보류", datetime.date(2026, 3, 1)],
                ],
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            wb, mapping_res = _write_and_map_workbook(Path(tmp), sheets_spec)
            loaded = load_tables(wb, mapping_res)
            self.assertEqual(loaded.tables["employees_current"][0]["grade_level"], "G1")
            self.assertEqual(loaded.tables["employees_current"][1]["grade_level"], "3")
            self.assertEqual(loaded.tables["promotion_reviews"][0]["from_level"], "G1")
            self.assertEqual(loaded.tables["promotion_reviews"][0]["to_level"], "G2")


if __name__ == "__main__":
    unittest.main()
