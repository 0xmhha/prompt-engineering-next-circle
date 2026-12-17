"""TDD tests for canonical schema and deterministic 3-stage mapping chain."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
CONFIG_DIR = PLUGIN_ROOT / "config"
RUN_PY = ENGINE_DIR / "run.py"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from test_xlsx import build_synthetic_xlsx  # noqa: E402

FIXTURE_SHEETS: list[tuple[str, list[str]]] = [
    ("개요", ["항목", "내용"]),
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
    ),
    (
        "hr_personnel_actions",
        ["action_id", "employee_id", "effective_date", "action_type", "description"],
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
    ),
    (
        "hr_leave_requests",
        ["request_id", "employee_id", "leave_type", "start_date", "requested_days", "status", "requested_at"],
    ),
    (
        "hr_training_enrollments",
        ["enrollment_id", "employee_id", "course_code", "status", "completed_at", "hours"],
    ),
    ("hr_oncall_shifts", ["oncall_shift_id", "employee_id", "week_start"]),
    ("hr_surveys", ["survey_id", "closed_at"]),
    ("hr_survey_questions", ["survey_id", "question_id", "seq", "dimension", "scale"]),
    ("hr_survey_responses", ["response_id", "survey_id", "employee_id", "status"]),
    ("hr_survey_answers", ["answer_id", "response_id", "question_id", "employee_id", "value"]),
    (
        "퇴사라벨",
        ["employee_id", "left", "left_any_90d", "left_any_180d", "left_date", "left_type", "observed_until", "label_definition"],
    ),
]


class TestSchemaAndMapping(unittest.TestCase):
    """Verify canonical schema classes/rules and deterministic 3-stage mapping."""

    def test_canonical_tables_and_column_classes(self) -> None:
        from hr_insight.schema import CANONICAL_TABLES, ColumnSpec, TableSpec

        expected_tables = {
            "employees_current",
            "employees_master",
            "compensation",
            "promotion_reviews",
            "personnel_actions",
            "performance_reviews",
            "attendance_monthly",
            "leave_requests",
            "training_enrollments",
            "oncall_shifts",
            "surveys",
            "survey_questions",
            "survey_responses",
            "survey_answers",
            "exit_labels",
        }
        self.assertEqual(set(CANONICAL_TABLES.keys()), expected_tables)
        for name, spec in CANONICAL_TABLES.items():
            self.assertIsInstance(spec, TableSpec)
            self.assertEqual(spec.name, name)
            for col in spec.columns.values():
                self.assertIsInstance(col, ColumnSpec)

        # Identifiers
        self.assertEqual(CANONICAL_TABLES["employees_current"].columns["employee_id"].column_class, "identifier")
        self.assertEqual(CANONICAL_TABLES["employees_current"].columns["name"].column_class, "identifier")
        self.assertEqual(CANONICAL_TABLES["employees_master"].columns["employee_id"].column_class, "identifier")
        self.assertEqual(CANONICAL_TABLES["employees_master"].columns["name"].column_class, "identifier")

        # Audit only
        for col_name in ("sex", "birth_date", "nationality", "marital_status", "residence_district"):
            self.assertEqual(CANONICAL_TABLES["employees_master"].columns[col_name].column_class, "audit_only")
        self.assertEqual(CANONICAL_TABLES["employees_current"].columns["age"].column_class, "audit_only")
        self.assertEqual(CANONICAL_TABLES["attendance_monthly"].columns["sick_days"].column_class, "audit_only")

        # Aggregate only
        self.assertEqual(CANONICAL_TABLES["survey_answers"].columns["value"].column_class, "aggregate_only")

        # Labels (ALL columns in exit_labels)
        for col in CANONICAL_TABLES["exit_labels"].columns.values():
            self.assertEqual(col.column_class, "label")

        # Key feature columns including contract_end_date, as_of, employment_status, employment_type
        for col_name in (
            "as_of",
            "contract_end_date",
            "employment_status",
            "employment_type",
            "base_annual_krw10k",
            "org_unit_name",
            "tenure_years",
        ):
            self.assertEqual(CANONICAL_TABLES["employees_current"].columns[col_name].column_class, "feature")

        # Dating & future-known rules matching 02-design.md §6
        self.assertEqual(CANONICAL_TABLES["employees_current"].future_known_columns, ("contract_end_date",))
        self.assertEqual(CANONICAL_TABLES["compensation"].future_known_columns, ("effective_to",))
        self.assertEqual(CANONICAL_TABLES["promotion_reviews"].future_known_columns, ("effective_date",))
        self.assertIn("pay_month", CANONICAL_TABLES["attendance_monthly"].dating_columns)
        self.assertIn("finalized_at", CANONICAL_TABLES["performance_reviews"].dating_columns)
        self.assertIn("status", CANONICAL_TABLES["performance_reviews"].dating_columns)
        self.assertIn("effective_date", CANONICAL_TABLES["personnel_actions"].dating_columns)
        self.assertIn("decided_at", CANONICAL_TABLES["promotion_reviews"].dating_columns)
        self.assertIn("effective_from", CANONICAL_TABLES["compensation"].dating_columns)
        self.assertIn("recorded_at", CANONICAL_TABLES["compensation"].dating_columns)
        self.assertIn("week_start", CANONICAL_TABLES["oncall_shifts"].dating_columns)
        self.assertIn("requested_at", CANONICAL_TABLES["leave_requests"].dating_columns)
        self.assertIn("start_date", CANONICAL_TABLES["leave_requests"].dating_columns)
        self.assertIn("completed_at", CANONICAL_TABLES["training_enrollments"].dating_columns)
        self.assertIn("closed_at", CANONICAL_TABLES["surveys"].dating_columns)

    def test_normalize_header(self) -> None:
        from hr_insight.mapping import normalize_header

        self.assertEqual(normalize_header("  Ｅｍｐｌｏｙｅｅ - ＩＤ  "), "employee_id")
        self.assertEqual(normalize_header("Overtime___Hours"), "overtime_hours")
        self.assertEqual(normalize_header("base annual-krw10k"), "base_annual_krw10k")
        self.assertEqual(normalize_header("　직원　번호　"), "직원_번호")

    def test_stage1_exact_fixture_match_and_fallback_when_altered(self) -> None:
        from hr_insight.mapping import resolve_mapping

        aliases_path = CONFIG_DIR / "aliases.json"
        fixture_path = CONFIG_DIR / "mapping-fixture.json"

        # Exact fixture match even with shuffled column & sheet order
        report = {
            "sheets": [
                {"name": name, "columns": list(reversed(cols)), "row_count": 10}
                for name, cols in reversed(FIXTURE_SHEETS)
            ]
        }
        result = resolve_mapping(report, aliases_path=aliases_path, fixture_mapping_path=fixture_path)
        self.assertEqual(result["strategy"], "fixture")
        self.assertEqual(result["unmapped"], [])
        self.assertIn("개요", result["ignored_sheets"])

        # Add one extra column -> must NOT match fixture, falls through to alias
        altered = {
            "sheets": [
                {
                    "name": name,
                    "columns": (cols + ["custom_extra_col"] if name == "v_employees_current" else list(cols)),
                    "row_count": 10,
                }
                for name, cols in FIXTURE_SHEETS
            ]
        }
        result2 = resolve_mapping(altered, aliases_path=aliases_path, fixture_mapping_path=fixture_path)
        self.assertEqual(result2["strategy"], "alias")
        self.assertEqual(
            [(u["sheet"], u["header"]) for u in result2["unmapped"]],
            [("v_employees_current", "custom_extra_col")],
        )

    def test_stage2_alias_matching_korean_english_no_fuzzy(self) -> None:
        from hr_insight.mapping import resolve_mapping

        aliases_path = CONFIG_DIR / "aliases.json"
        fixture_path = CONFIG_DIR / "mapping-fixture.json"

        report = {
            "sheets": [
                {
                    "name": "직원현황",
                    "columns": [
                        "  Ｅｍｐｌｏｙｅｅ - ＩＤ ",
                        "성명",
                        "부서명",
                        "연봉",
                        "입사일자",
                        "주민등록번호",
                        "휴대폰번호",
                        "이메일",
                        "employe_id",       # near-miss typo -> MUST NOT fuzzy match
                        "employee_ids",     # near-miss typo -> MUST NOT fuzzy match
                    ],
                    "row_count": 25,
                },
                {
                    "name": "인사기본",
                    "columns": ["사번", "성별", "생년월일", "거주구"],
                    "row_count": 25,
                },
                {
                    "name": "휴가신청",
                    "columns": ["사번", "휴가유형", "휴가시작일", "신청일수", "상태", "신청일"],
                    "row_count": 40,
                },
                {
                    "name": "퇴사라벨",
                    "columns": ["employee_id", "left_any_180d"],
                    "row_count": 25,
                },
            ]
        }
        res = resolve_mapping(report, aliases_path=aliases_path, fixture_mapping_path=fixture_path)
        self.assertEqual(res["strategy"], "alias")

        by_key = {(m["sheet"], m["header"]): m for m in res["mapped"]}
        self.assertEqual(by_key[("직원현황", "  Ｅｍｐｌｏｙｅｅ - ＩＤ ")]["canonical_column"], "employee_id")
        self.assertEqual(by_key[("직원현황", "  Ｅｍｐｌｏｙｅｅ - ＩＤ ")]["column_class"], "identifier")
        self.assertEqual(by_key[("직원현황", "주민등록번호")]["column_class"], "hard_drop")
        self.assertEqual(by_key[("직원현황", "휴대폰번호")]["column_class"], "hard_drop")
        self.assertEqual(by_key[("직원현황", "이메일")]["column_class"], "hard_drop")
        self.assertEqual(by_key[("인사기본", "성별")]["column_class"], "audit_only")
        self.assertEqual(by_key[("인사기본", "생년월일")]["column_class"], "audit_only")
        self.assertEqual(by_key[("인사기본", "거주구")]["column_class"], "audit_only")
        self.assertEqual(by_key[("휴가신청", "상태")]["canonical_table"], "leave_requests")
        self.assertEqual(by_key[("퇴사라벨", "employee_id")]["column_class"], "label")

        unmapped_headers = [u["header"] for u in res["unmapped"]]
        self.assertEqual(unmapped_headers, ["employe_id", "employee_ids"])

    def test_stage3_template_generation_and_user_mapping_overlay_via_cli(self) -> None:
        from hr_insight.mapping import MappingError, resolve_mapping, write_mapping_template

        aliases_path = CONFIG_DIR / "aliases.json"
        fixture_path = CONFIG_DIR / "mapping-fixture.json"

        sheet_xml = (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData>"
            '<row r="1">'
            '<c r="A1" t="inlineStr"><is><t>사번</t></is></c>'
            '<c r="B1" t="inlineStr"><is><t>커스텀부서</t></is></c>'
            '<c r="C1" t="inlineStr"><is><t>개인비고</t></is></c>'
            "</row>"
            '<row r="2">'
            '<c r="A2" t="inlineStr"><is><t>E100</t></is></c>'
            '<c r="B2" t="inlineStr"><is><t>HIDDEN_TEAM_VALUE</t></is></c>'
            '<c r="C2" t="inlineStr"><is><t>HIDDEN_NOTE_VALUE</t></is></c>'
            "</row>"
            "</sheetData>"
            "</worksheet>"
        )
        raw_xlsx = build_synthetic_xlsx([{"name": "직원현황", "xml": sheet_xml}])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            xlsx_path = tmp_dir / "custom.xlsx"
            xlsx_path.write_bytes(raw_xlsx)
            template_path = tmp_dir / "mapping-template.json"

            # Step A: run `map` with --out-template
            proc1 = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "map",
                    str(xlsx_path),
                    "--out-template",
                    str(template_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc1.returncode, 0, msg=proc1.stdout + proc1.stderr)
            self.assertNotIn("HIDDEN_TEAM_VALUE", proc1.stdout)
            self.assertNotIn("HIDDEN_NOTE_VALUE", proc1.stdout)
            out1 = json.loads(proc1.stdout)
            self.assertEqual(len(out1["unmapped"]), 2)
            self.assertTrue(template_path.exists())

            tmpl = json.loads(template_path.read_text(encoding="utf-8"))
            self.assertEqual(len(tmpl["mappings"]), 2)
            # User fills in canonical mapping + explicit ignore
            tmpl["mappings"][0]["canonical_table"] = "employees_current"
            tmpl["mappings"][0]["canonical_column"] = "org_unit_name"
            tmpl["mappings"][0]["column_class"] = "feature"
            tmpl["mappings"][1]["column_class"] = "ignore"

            user_map_path = tmp_dir / "user-mapping.json"
            user_map_path.write_text(json.dumps(tmpl, ensure_ascii=False, indent=2), encoding="utf-8")

            # Step B: re-run `map --mapping` deterministically
            proc2 = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "map",
                    str(xlsx_path),
                    "--mapping",
                    str(user_map_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc2.returncode, 0, msg=proc2.stdout + proc2.stderr)
            out2 = json.loads(proc2.stdout)
            self.assertEqual(out2["unmapped"], [])
            mapped_cols = {(m["sheet"], m["header"]): m for m in out2["mapped"]}
            self.assertEqual(mapped_cols[("직원현황", "커스텀부서")]["canonical_column"], "org_unit_name")
            self.assertEqual(mapped_cols[("직원현황", "커스텀부서")]["source"], "user")

            # Step C: Attempting to downgrade protected attribute sex -> feature must fail (exit 2)
            bad_map = {
                "mappings": [
                    {
                        "sheet": "직원현황",
                        "header": "커스텀부서",
                        "canonical_table": "employees_master",
                        "canonical_column": "sex",
                        "column_class": "feature",
                    }
                ]
            }
            bad_path = tmp_dir / "bad-mapping.json"
            bad_path.write_text(json.dumps(bad_map), encoding="utf-8")
            with self.assertRaises(MappingError):
                resolve_mapping(
                    {"sheets": [{"name": "직원현황", "columns": ["커스텀부서"], "row_count": 1}]},
                    aliases_path=aliases_path,
                    fixture_mapping_path=fixture_path,
                    user_mapping_path=bad_path,
                )
            proc_bad = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "map", str(xlsx_path), "--mapping", str(bad_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_bad.returncode, 2)

            # Verify write_mapping_template directly
            out_t = tmp_dir / "direct-template.json"
            write_mapping_template([{"sheet": "S1", "header": "H1", "row_count": 5}], out_t)
            self.assertTrue(out_t.exists())

    def test_full_16_sheet_fixture_xlsx_cli_inspect_and_map_zero_cell_values(self) -> None:
        sheets_spec: list[dict] = []
        sentinels = []
        for s_name, cols in FIXTURE_SHEETS:
            hdr_cells = "".join(
                f'<c r="{chr(65 + i) if i < 26 else "A" + chr(65 + i - 26)}1" t="inlineStr"><is><t>{c}</t></is></c>'
                for i, c in enumerate(cols)
            )
            sentinel = f"SENTINEL_{s_name}_VAL"
            sentinels.append(sentinel)
            row2_cells = "".join(
                f'<c r="{chr(65 + i) if i < 26 else "A" + chr(65 + i - 26)}2" t="inlineStr"><is><t>{sentinel}_{i}</t></is></c>'
                for i in range(len(cols))
            )
            xml = (
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData><row r=\"1\">{hdr_cells}</row><row r=\"2\">{row2_cells}</row></sheetData>"
                "</worksheet>"
            )
            sheets_spec.append({"name": s_name, "xml": xml})

        raw = build_synthetic_xlsx(sheets_spec)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "synthetic_fixture.xlsx"
            p.write_bytes(raw)

            proc_insp = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "inspect", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_insp.returncode, 0, msg=proc_insp.stdout + proc_insp.stderr)
            insp_json = json.loads(proc_insp.stdout)
            self.assertEqual(len(insp_json["sheets"]), 16)
            for s in sentinels:
                self.assertNotIn(s, proc_insp.stdout)

            proc_map = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "map", str(p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_map.returncode, 0, msg=proc_map.stdout + proc_map.stderr)
            map_json = json.loads(proc_map.stdout)
            self.assertEqual(map_json["strategy"], "fixture")
            self.assertEqual(map_json["unmapped"], [])
            self.assertEqual(map_json["mapped_count"], 115)
            for s in sentinels:
                self.assertNotIn(s, proc_map.stdout)


if __name__ == "__main__":
    unittest.main()
