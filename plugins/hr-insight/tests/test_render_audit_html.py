"""TDD tests for render/ (org, HR-only, fallback), audit_html.py, and run.py CLI E2E."""

from __future__ import annotations

import copy
import datetime
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"
RUN_PY = ENGINE_DIR / "run.py"
PHRASES_PATH = CONFIG_DIR / "phrases.ko.json"
FORBIDDEN_PATH = CONFIG_DIR / "forbidden-phrases.json"
FROZEN_MODEL_PATH = CONFIG_DIR / "model" / "scorecard-v1-frozen.json"
HOLDOUT_RESULT_PATH = CONFIG_DIR / "model" / "holdout-result.json"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.aggregate import compute_aggregates  # noqa: E402
from hr_insight.canonical import canonical_sha256  # noqa: E402
from hr_insight.fairness import run_fairness_audit  # noqa: E402
from hr_insight.model import ModelGateState  # noqa: E402
from hr_insight.summary import build_safe_summary  # noqa: E402
from test_aggregate import _build_full_pipeline_inputs  # noqa: E402
from test_fairness_summary import _make_fairness_inputs  # noqa: E402


def _extract_embedded_json(html_text: str) -> dict:
    m = re.search(
        r'<script[^>]*\bid=["\']hr-insight-data["\'][^>]*>(.*?)</script>',
        html_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        raise AssertionError("Missing <script type='application/json' id='hr-insight-data'>")
    return json.loads(m.group(1))


def _replace_embedded_json(html_text: str, new_data: dict) -> str:
    from hr_insight.render.html_common import safe_json_for_script

    safe_str = safe_json_for_script(new_data)
    replaced, n = re.subn(
        r'(<script[^>]*\bid=["\']hr-insight-data["\'][^>]*>)(.*?)(</script>)',
        lambda m: f"{m.group(1)}{safe_str}{m.group(3)}",
        html_text,
        count=1,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if n != 1:
        raise AssertionError("Failed to locate #hr-insight-data block for test mutation")
    return replaced


def _build_rendered_fixtures(
    *,
    include_salaries: str = "all",
    small_div_size: int = 3,
    not_validated_banner: bool = False,
    top_tie_banner: bool = False,
    ties_high: int = 2,
    ties_med: int = 3,
    suppress_aggregates: bool = False,
):
    as_of = datetime.date(2026, 4, 30)
    at, fr, qr, sr = _build_full_pipeline_inputs(
        as_of=as_of,
        include_salaries=include_salaries,
        contract_end_count=2,
        small_div_size=small_div_size,
    )
    agg_full = compute_aggregates(
        at,
        fr,
        qr,
        as_of=as_of,
        horizon_days=180,
        annual_rate=0.15,
        score_result=sr,
        fallback_mode=False,
        suppress_aggregates=suppress_aggregates,
    )
    audit_tables, _, _ = _make_fairness_inputs(as_of=as_of)
    first_30 = list(fr.employee_ids[:30])
    for row, new_id in zip(audit_tables["employees"], first_30):
        row["employee_id"] = new_id
    for row in audit_tables["attendance_sick_days"]:
        idx = int(row["employee_id"].split("_")[1]) - 1
        row["employee_id"] = first_30[idx]
    for row in audit_tables["health_leave_requests"]:
        idx = int(row["employee_id"].split("_")[1]) - 1
        row["employee_id"] = first_30[idx]
    band_by_emp = {r["employee_id"]: r["band"] for r in sr.employee_records}
    fairness_rep = run_fairness_audit(
        audit_tables,
        fr.employee_ids,
        band_by_emp,
        as_of=as_of,
        k=5,
        suppress_small_groups=suppress_aggregates,
    )

    inspect_report = {
        "file": "synthetic.xlsx",
        "sheets": [
            {
                "name": "v_employees_current",
                "columns": ["employee_id", "division_name"],
                "row_count": len(fr.employee_ids),
            }
        ],
        "hidden_sheets": [],
        "comment_counts": {},
        "total_comments": 0,
    }
    gate_full = ModelGateState(
        mode="dev" if not_validated_banner else "full",
        model_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
        model_sha256="a" * 64,
        model_version="scorecard-v1",
        horizon_days=180,
        holdout_status="unvalidated" if not_validated_banner else "passed",
        survey_variant_active=False,
        not_validated_banner=not_validated_banner,
        active_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
        notices=("Using default model.",),
    )
    summary_full = build_safe_summary(
        inspect_report=inspect_report,
        quality_result=qr,
        aggregates=agg_full,
        fairness_report=fairness_rep,
        gate_state=gate_full,
        as_of=as_of,
        annual_rate=0.15,
        excluded_objector_count=0,
    )
    tie_info = {
        "ties_placed_lower_high": ties_high,
        "ties_placed_lower_medium": ties_med,
        "top_tie_banner": top_tie_banner,
    }

    agg_fb = compute_aggregates(
        at,
        fr,
        qr,
        as_of=as_of,
        horizon_days=180,
        annual_rate=None,
        score_result=None,
        fallback_mode=True,
        suppress_aggregates=suppress_aggregates,
    )
    gate_fb = ModelGateState(
        mode="fallback",
        model_spec={"family": "M0", "version": "scorecard-v1", "horizon_days": 180},
        model_sha256="a" * 64,
        model_version="scorecard-v1",
        horizon_days=180,
        holdout_status="failed",
        survey_variant_active=False,
        not_validated_banner=False,
        active_spec=None,
        notices=("Holdout failed; fallback mode.",),
    )
    summary_fb = build_safe_summary(
        inspect_report=inspect_report,
        quality_result=qr,
        aggregates=agg_fb,
        fairness_report=None,
        gate_state=gate_fb,
        as_of=as_of,
        annual_rate=None,
        excluded_objector_count=0,
    )
    return {
        "as_of": as_of,
        "at": at,
        "fr": fr,
        "qr": qr,
        "sr": sr,
        "agg_full": agg_full,
        "fairness_rep": fairness_rep,
        "gate_full": gate_full,
        "summary_full": summary_full,
        "tie_info": tie_info,
        "agg_fb": agg_fb,
        "gate_fb": gate_fb,
        "summary_fb": summary_fb,
    }


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _col_letter(idx: int) -> str:
    res = ""
    n = idx
    while True:
        res = chr(65 + (n % 26)) + res
        n = n // 26 - 1
        if n < 0:
            break
    return res


def _build_synthetic_xlsx_bytes(sheets: list[tuple[str, list[str], list[list[object]]]]) -> bytes:
    buf = io.BytesIO()
    overrides = [
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    ]
    sheet_tags = []
    wb_rels = []
    sheet_files: list[tuple[str, str]] = []

    for s_idx, (name, headers, rows) in enumerate(sheets, start=1):
        overrides.append(
            f'<Override PartName="/xl/worksheets/sheet{s_idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        sheet_tags.append(
            f'<sheet name="{_xml_escape(name)}" sheetId="{s_idx}" r:id="rId{s_idx}"/>'
        )
        wb_rels.append(
            f'<Relationship Id="rId{s_idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{s_idx}.xml"/>'
        )
        xml_rows = []
        all_rows = [headers] + rows
        for r_idx, row_vals in enumerate(all_rows, start=1):
            cells = []
            for c_idx, val in enumerate(row_vals):
                if val is None:
                    continue
                ref = f"{_col_letter(c_idx)}{r_idx}"
                if isinstance(val, bool):
                    cells.append(f'<c r="{ref}" t="b"><v>{1 if val else 0}</v></c>')
                elif isinstance(val, (int, float)):
                    cells.append(f'<c r="{ref}"><v>{val}</v></c>')
                else:
                    cells.append(
                        f'<c r="{ref}" t="inlineStr"><is><t>{_xml_escape(str(val))}</t></is></c>'
                    )
            xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
        sheet_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData>{"".join(xml_rows)}</sheetData>'
            "</worksheet>"
        )
        sheet_files.append((f"xl/worksheets/sheet{s_idx}.xml", sheet_xml))

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'{"".join(overrides)}'
        "</Types>"
    ).replace(
        "openxmlformats.org/package/2006/relationships",
        "openxmlformats.org/package/2006/relationships",
    )
    # Use proper rels content type
    content_types = content_types.replace(
        'ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"',
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"',
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<workbookPr date1904="0"/>'
        f'<sheets>{"".join(sheet_tags)}</sheets>'
        "</workbook>"
    )
    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'{"".join(wb_rels)}'
        "</Relationships>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml)
        for path_in_zip, xml_str in sheet_files:
            zf.writestr(path_in_zip, xml_str)
    return buf.getvalue()


def _make_e2e_workbook_bytes(
    *,
    as_of_str: str = "2026-04-30",
    include_salaries: bool = True,
    include_xss_division: bool = False,
) -> tuple[bytes, list[str]]:
    """Build a synthetic multi-sheet workbook with >=30 active employees, small team, on-leave, and late rows."""
    emp_headers = [
        "employee_id",
        "as_of",
        "name",
        "division_name",
        "org_unit_name",
        "job_family",
        "grade_level",
        "employment_type",
        "contract_end_date",
        "employment_status",
        "base_annual_krw10k",
        "hire_date",
        "tenure_years",
        "annual_leave_granted",
        "annual_leave_used",
        "last_rating",
    ]
    master_headers = [
        "employee_id",
        "name",
        "sex",
        "birth_date",
        "hire_date",
        "nationality",
        "marital_status",
        "residence_district",
    ]
    att_headers = ["employee_id", "pay_month", "overtime_hours", "absent_days", "sick_days"]
    comp_headers = [
        "comp_id",
        "employee_id",
        "effective_from",
        "recorded_at",
        "base_annual_krw10k",
        "band_min_krw10k",
        "band_max_krw10k",
        "change_reason",
        "change_pct",
    ]

    # DivSmall: 3 (<5), DivMed: 14 (2 teams x 7), DivBig: 16 (2 teams x 8), plus 1 on-leave, 1 objector
    layout = [
        ("<script>alert(1)</script>" if include_xss_division else "DivSmall", "SmallTeam", 3),
        ("DivMed", "MedTeamA", 7),
        ("DivMed", "MedTeamB", 7),
        ("DivBig", "BigTeamA", 8),
        ("DivBig", "BigTeamB", 8),
    ]
    emp_rows: list[list[object]] = []
    master_rows: list[list[object]] = []
    att_rows: list[list[object]] = []
    comp_rows: list[list[object]] = []
    all_secret_idents: list[str] = []

    idx = 0
    for div, team, cnt in layout:
        for j in range(cnt):
            idx += 1
            eid = f"SYN_{idx:03d}"
            ename = f"합성직원_{idx:03d}"
            all_secret_idents.extend([eid, ename])
            sal = (6200.0 + (idx % 5) * 400.0) if include_salaries else None
            tenure = 0.4 if idx % 6 == 0 else (1.5 + (idx % 7))
            hire_dt = "2025-12-01" if tenure < 1.0 else "2022-03-01"
            is_fixed = idx <= 2
            emp_rows.append(
                [
                    eid,
                    as_of_str,
                    ename,
                    div,
                    team,
                    "Eng" if idx % 2 == 0 else "Biz",
                    "G2" if idx % 2 == 0 else "G3",
                    "계약직" if is_fixed else "정규직",
                    "2026-06-15" if is_fixed else None,
                    "재직",
                    sal,
                    hire_dt,
                    tenure,
                    15.0,
                    float(3 + (idx % 8)),
                    "A" if idx % 4 == 0 else "B",
                ]
            )
            master_rows.append(
                [
                    eid,
                    ename,
                    "M" if idx % 2 == 0 else "F",
                    "1992-05-01" if idx % 2 == 0 else "1986-08-01",
                    hire_dt,
                    "KR",
                    "기혼" if idx % 3 == 0 else "미혼",
                    "서울특별시 강남구" if idx % 2 == 0 else "경기도 성남시",
                ]
            )
            for m_str, ot in (
                ("2025-11", 10.0),
                ("2025-12", 10.0),
                ("2026-01", 10.0),
                ("2026-02", 22.0),
                ("2026-03", 24.0),
                ("2026-04", 26.0),
                ("2026-05", 99.0),  # post-as_of row -> must be cut!
            ):
                att_rows.append([eid, m_str, ot, 1.0 if (idx % 7 == 0 and m_str == "2026-04") else 0.0, 0.0])
            if sal is not None:
                comp_rows.append(
                    [f"CMP_{idx}", eid, "2026-01-01", "2026-01-02", sal, 5000.0, 8500.0, "정기인상", 2.0]
                )

    # Add 1 on-leave employee and 1 objecting employee (to be excluded via --exclude-ids)
    for special_eid, special_name, status in (
        ("SYN_LEAVE", "휴직자_테스트", "휴직"),
        ("SYN_OBJ", "거부자_테스트", "재직"),
    ):
        all_secret_idents.extend([special_eid, special_name])
        emp_rows.append(
            [
                special_eid,
                as_of_str,
                special_name,
                "DivBig",
                "BigTeamA",
                "Eng",
                "G2",
                "정규직",
                None,
                status,
                6500.0 if include_salaries else None,
                "2023-01-01",
                3.3,
                15.0,
                5.0,
                "B",
            ]
        )
        master_rows.append(
            [special_eid, special_name, "M", "1990-01-01", "2023-01-01", "KR", "미혼", "서울특별시 서초구"]
        )

    xlsx_bytes = _build_synthetic_xlsx_bytes(
        [
            ("employees_current", emp_headers, emp_rows),
            ("employees_master", master_headers, master_rows),
            ("attendance_monthly", att_headers, att_rows),
            ("compensation", comp_headers, comp_rows),
        ]
    )
    return xlsx_bytes, all_secret_idents


class TestHtmlCommonAndRenderers(unittest.TestCase):
    """Verify html_common, org_dashboard, hr_dashboard, and fallback_dashboard contracts."""

    def test_html_common_csp_json_escaping_and_formula_neutralization(self) -> None:
        from hr_insight.render.html_common import (
            CSP_POLICY,
            USAGE_LIMIT_KO,
            esc,
            neutralize_formula_cell,
            safe_json_for_script,
        )

        self.assertEqual(
            CSP_POLICY,
            "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "img-src data:; object-src 'none'; base-uri 'none'; form-action 'none'",
        )

        tricky = {
            "xss": "</script><script>alert(1)</script>",
            "amp": "A & B > C < D",
            "sep": "line1\u2028line2\u2029line3",
        }
        dumped = safe_json_for_script(tricky)
        self.assertNotIn("</script>", dumped.lower())
        self.assertNotIn("<", dumped)
        self.assertNotIn(">", dumped)
        self.assertNotIn("&", dumped)
        self.assertNotIn("\u2028", dumped)
        self.assertNotIn("\u2029", dumped)
        self.assertIn("\\u003c/script\\u003e", dumped)
        self.assertIn("\\u0026", dumped)
        self.assertIn("\\u2028", dumped)
        self.assertIn("\\u2029", dumped)
        self.assertEqual(json.loads(dumped), tricky)

        self.assertEqual(esc('<script>"\'&'), "&lt;script&gt;&quot;&#x27;&amp;")
        self.assertEqual(esc(None), "")

        for prefix in ("=", "+", "-", "@", "\t", "\r"):
            raw = f"{prefix}CMD|calc"
            self.assertEqual(neutralize_formula_cell(raw), "'" + raw)
        self.assertEqual(neutralize_formula_cell("normal_cell"), "normal_cell")
        self.assertEqual(neutralize_formula_cell(None), "")

        # FR-47 / FR-48 Korean usage limits
        for kw in ("징계", "인사평가", "급여", "해고", "승진", "지원", "사람"):
            self.assertIn(kw, USAGE_LIMIT_KO)

    def test_org_dashboard_blocks_d30_d32_funnel_slices_and_narrative_slot(self) -> None:
        from hr_insight.audit_html import audit_org_html
        from hr_insight.render import (
            NARRATIVE_END_MARKER,
            NARRATIVE_START_MARKER,
            render_org_dashboard,
            render_org_with_narrative,
        )

        fx = _build_rendered_fixtures(
            include_salaries="partial",
            small_div_size=3,
            not_validated_banner=True,
            top_tie_banner=True,
            ties_high=2,
            ties_med=4,
        )
        phrases = json.loads(PHRASES_PATH.read_text(encoding="utf-8"))
        driver_titles = {k: v["title"] for k, v in phrases["drivers"].items()}

        html_out = render_org_dashboard(
            fx["summary_full"],
            replacement_cost=fx["agg_full"]["replacement_cost"],
            band_tie_info=fx["tie_info"],
            build_time="2026-12-08T12:00:00Z",
            driver_titles=driver_titles,
        )

        # CSP & Header & D25 & dev banner
        self.assertIn("default-src 'none'", html_out)
        self.assertIn("HR 부서 내부 전용", html_out)
        self.assertIn("2026-04-30", html_out)
        self.assertIn("scorecard-v1", html_out)
        self.assertIn("미검증 (--dev)", html_out)
        self.assertIn("계약만료", html_out)
        self.assertIn("동점자", html_out)
        self.assertIn("10%", html_out)

        # Slices & 2D division explorer + suppression marker
        self.assertIn("억제됨", html_out)
        self.assertIn("본부 × 직군", html_out)
        self.assertIn("본부 × 직급", html_out)
        self.assertIn("본부 × 근속구간", html_out)
        self.assertNotIn("팀 ×", html_out)

        # Funnel plot SVG + team table
        self.assertIn("<svg", html_out)
        self.assertIn("Spiegelhalter", html_out)
        self.assertIn("BigTeam1", html_out)

        # D32 Replacement cost: citations, coverage, horizon non-forecast label, custom % clamp
        self.assertIn("CAP 2012", html_out)
        self.assertIn("Work Institute", html_out)
        self.assertIn("Gallup", html_out)
        self.assertIn("예측치가 아님", html_out)
        self.assertIn("180일", html_out)
        self.assertIn('max="300"', html_out)
        self.assertIn("연봉 보유", html_out)

        # Embedded JSON must NOT contain fairness_audit, employee IDs, names, or audit_only fields
        embedded = _extract_embedded_json(html_out)
        self.assertNotIn("fairness_audit", embedded)
        for rec in fx["sr"].employee_records:
            self.assertNotIn(rec["employee_id"], html_out)
            self.assertNotIn(rec["name"], html_out)

        # Narrative insertion escapes script tags safely
        self.assertIn(NARRATIVE_START_MARKER, html_out)
        self.assertIn(NARRATIVE_END_MARKER, html_out)
        with_nar = render_org_with_narrative(
            html_out,
            "2026-04-30 기준 재직 인원은 53명이며 <script>alert(1)</script> 테스트입니다.",
        )
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", with_nar)
        self.assertNotIn("<script>alert(1)</script>", with_nar)

        forbidden_ids = [r["employee_id"] for r in fx["sr"].employee_records] + [
            r["name"] for r in fx["sr"].employee_records
        ]
        audit_res = audit_org_html(
            with_nar,
            as_of=fx["as_of"],
            forbidden_identifiers=forbidden_ids,
            fallback_mode=False,
        )
        self.assertTrue(audit_res.passed, msg=audit_res.violations)

        # No-salary case shows notice cleanly
        fx_nosal = _build_rendered_fixtures(include_salaries="none", small_div_size=5)
        html_nosal = render_org_dashboard(
            fx_nosal["summary_full"],
            replacement_cost=fx_nosal["agg_full"]["replacement_cost"],
            band_tie_info=fx_nosal["tie_info"],
            build_time="2026-12-08T12:00:00Z",
        )
        self.assertIn("연봉 데이터가 없어 대체비용 시나리오를 표시하지 않습니다.", html_nosal)
        self.assertTrue(audit_org_html(html_nosal, as_of=fx_nosal["as_of"]).passed)

    def test_hr_dashboard_fairness_per_person_phrases_and_no_bare_decimals(self) -> None:
        from hr_insight.audit_html import audit_hr_html
        from hr_insight.render.hr_dashboard import build_hr_payload, render_hr_dashboard

        fx = _build_rendered_fixtures(include_salaries="all", small_div_size=3, suppress_aggregates=False)
        # Re-run fairness with small nationality (<5) to verify D33 small-sample caution rendering
        at_small, _, _ = _make_fairness_inputs(as_of=fx["as_of"], include_small_nationality=True)
        first_30 = list(fx["fr"].employee_ids[:30])
        for row, new_id in zip(at_small["employees"], first_30):
            row["employee_id"] = new_id
        for row in at_small["attendance_sick_days"]:
            idx = int(row["employee_id"].split("_")[1]) - 1
            row["employee_id"] = first_30[idx]
        for row in at_small["health_leave_requests"]:
            idx = int(row["employee_id"].split("_")[1]) - 1
            row["employee_id"] = first_30[idx]
        band_by_emp = {r["employee_id"]: r["band"] for r in fx["sr"].employee_records}
        fairness_small_nat = run_fairness_audit(
            at_small, fx["fr"].employee_ids, band_by_emp, as_of=fx["as_of"], k=5
        )

        # Verify D34 name masking ('홍길동' -> '홍*동') and HTML escaping of XSS in org unit
        sr_copy = copy.deepcopy(fx["sr"])
        sr_copy.employee_records[0]["name"] = "홍길동"
        sr_copy.employee_records[1]["name"] = "남궁민수"
        sr_copy.employee_records[2]["org_unit_name"] = "팀<script>alert(9)</script>"

        phrases = json.loads(PHRASES_PATH.read_text(encoding="utf-8"))
        payload1 = build_hr_payload(
            score_result=sr_copy,
            aggregates=fx["agg_full"],
            fairness_report=fairness_small_nat,
            phrases_config=phrases,
            as_of=fx["as_of"],
            purpose="지원 면담 계획 수립",
            gate_state=fx["gate_full"],
        )
        payload2 = build_hr_payload(
            score_result=sr_copy,
            aggregates=fx["agg_full"],
            fairness_report=fairness_small_nat,
            phrases_config=phrases,
            as_of=fx["as_of"],
            purpose="지원 면담 계획 수립",
            gate_state=fx["gate_full"],
        )
        self.assertEqual(canonical_sha256(payload1), canonical_sha256(payload2))
        masked_by_id = {e["employee_id"]: e["masked_name"] for e in payload1["employees"]}
        self.assertEqual(masked_by_id[sr_copy.employee_records[0]["employee_id"]], "홍*동")
        self.assertEqual(masked_by_id[sr_copy.employee_records[1]["employee_id"]], "남**수")

        hr_html = render_hr_dashboard(
            payload1,
            band_tie_info=fx["tie_info"],
            build_time="2026-12-08T12:00:00Z",
        )
        self.assertIn("default-src 'none'", hr_html)
        self.assertIn("HR 담당자 로컬 전용", hr_html)
        self.assertIn("지원 면담 계획 수립", hr_html)
        self.assertIn("소표본 n&lt;5 · 해석 주의", hr_html)
        self.assertIn("낙인 위험", html_text := hr_html)
        self.assertIn("10-15%", html_text)
        self.assertIn("입력 이직률 기반 모델 추정 구간", html_text)
        self.assertIn("홍*동", html_text)
        self.assertIn("남**수", html_text)
        self.assertNotIn("홍길동", html_text)
        self.assertNotIn("남궁민수", html_text)
        # Escaped XSS in org_unit & no raw <script>alert(9)
        self.assertIn("&lt;script&gt;alert(9)&lt;/script&gt;", html_text)
        self.assertNotIn("<script>alert(9)</script>", html_text)
        # D34 HR HTML auditor passes cleanly and catches raw unmasked name leaks
        raw_names = [r["name"] for r in sr_copy.employee_records]
        self.assertTrue(audit_hr_html(hr_html, raw_names=raw_names, as_of=fx["as_of"]).passed)
        self.assertFalse(
            audit_hr_html(hr_html.replace("홍*동", "홍길동", 1), raw_names=raw_names, as_of=fx["as_of"]).passed
        )

        # Must refuse fallback mode
        with self.assertRaises(ValueError):
            build_hr_payload(
                score_result=sr_copy,
                aggregates=fx["agg_fb"],
                fairness_report=fairness_small_nat,
                phrases_config=phrases,
                as_of=fx["as_of"],
                purpose="forbidden",
                gate_state=fx["gate_fb"],
            )

    def test_fallback_dashboard_fr38_fr39_and_passes_audit(self) -> None:
        from hr_insight.audit_html import audit_org_html
        from hr_insight.render import render_fallback_dashboard, render_org_with_narrative

        fx = _build_rendered_fixtures(include_salaries="all", small_div_size=3)
        fb_html = render_fallback_dashboard(
            fx["summary_fb"],
            build_time="2026-12-08T12:00:00Z",
        )
        self.assertIn("default-src 'none'", fb_html)
        self.assertIn("모델 미사용 — 대체 조직 뷰 (HR 부서 내부 전용)", fb_html)
        self.assertIn("초과근무", fb_html)
        self.assertIn("연차", fb_html)
        self.assertIn("급여 밴드", fb_html)
        self.assertIn("설문", fb_html)
        self.assertIn("계약만료", fb_html)

        # Zero risk counts, bands, expected exits, funnel plot, replacement cost
        embedded = _extract_embedded_json(fb_html)
        self.assertEqual(embedded["mode"], "fallback")
        self.assertIsNone(embedded.get("funnel_plot"))
        self.assertIsNone(embedded.get("replacement_cost"))
        self.assertIsNone(embedded.get("driver_themes"))
        self.assertNotIn("band_counts", embedded["key_counts"])
        self.assertNotIn("band_shares", embedded["key_counts"])
        self.assertNotIn("expected_exits", fb_html)
        self.assertNotIn("Spiegelhalter", fb_html)
        self.assertNotIn("대체비용 시나리오", fb_html)

        fb_with_nar = render_org_with_narrative(
            fb_html,
            "2026-04-30 기준 전체 재직 인원은 53명이며 모델 미사용 대체 뷰입니다.",
        )
        forbidden_ids = [r["employee_id"] for r in fx["sr"].employee_records] + [
            r["name"] for r in fx["sr"].employee_records
        ]
        res = audit_org_html(
            fb_with_nar,
            as_of=fx["as_of"],
            forbidden_identifiers=forbidden_ids,
            fallback_mode=True,
        )
        self.assertTrue(res.passed, msg=res.violations)

    def test_all_rendered_dashboards_have_valid_inline_js(self) -> None:
        import shutil
        from hr_insight.render import (
            build_hr_payload,
            render_fallback_dashboard,
            render_hr_dashboard,
            render_org_dashboard,
        )

        fx = _build_rendered_fixtures(include_salaries="all", small_div_size=3)
        phrases = json.loads(PHRASES_PATH.read_text(encoding="utf-8"))
        org_html = render_org_dashboard(
            fx["summary_full"],
            replacement_cost=fx["agg_full"]["replacement_cost"],
            band_tie_info=fx["tie_info"],
            operational_metrics=fx["agg_full"]["operational_metrics"],
        )
        self.assertNotIn("zero-view-toggle", org_html)
        self.assertNotIn("보기 B", org_html)
        self.assertIn("cross-cell-empty", org_html)
        hr_payload = build_hr_payload(
            score_result=fx["sr"],
            aggregates=fx["agg_full"],
            fairness_report=fx["fairness_rep"],
            phrases_config=phrases,
            as_of=fx["as_of"],
            purpose="JS 구문 검증",
            gate_state=fx["gate_full"],
        )
        hr_html = render_hr_dashboard(hr_payload, band_tie_info=fx["tie_info"])
        fb_html = render_fallback_dashboard(fx["summary_fb"])

        node_bin = shutil.which("node")
        with tempfile.TemporaryDirectory() as tmp:
            for label, doc in (("org", org_html), ("hr", hr_html), ("fallback", fb_html)):
                scripts = re.findall(r"<script(?![^>]*application/json)[^>]*>(.*?)</script>", doc, re.S)
                self.assertGreaterEqual(len(scripts), 1, msg=f"Missing inline JS in {label}")
                for idx, script in enumerate(scripts):
                    # Verify no unterminated string literal on any single JS line + full syntax check via node
                    for lineno, line in enumerate(script.splitlines(), start=1):
                        stripped = line.strip()
                        if stripped.startswith("//"):
                            continue
                        # Strip escaped chars, single-quoted strings, and regex literals before quote parity check
                        cleaned = re.sub(r"\\.", "", stripped)
                        cleaned = re.sub(r"'[^']*'", "", cleaned)
                        cleaned = re.sub(r"/[^/\n]+/[gimsuy]*", "", cleaned)
                        self.assertEqual(
                            cleaned.count('"') % 2,
                            0,
                            msg=f"Unterminated double-quoted JS string in {label} line {lineno}: {line!r}",
                        )
                    if node_bin:
                        js_path = Path(tmp) / f"{label}_{idx}.js"
                        js_path.write_text(script, encoding="utf-8")
                        proc = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
                        self.assertEqual(proc.returncode, 0, msg=f"{label} JS syntax error: {proc.stderr}")


class TestAuditHtmlViolations(unittest.TestCase):
    """Independently test every violation check in audit_html.py (FR-42)."""

    def _base_clean_org_html(self, *, suppress_aggregates: bool = True):
        from hr_insight.render import render_org_dashboard

        fx = _build_rendered_fixtures(
            include_salaries="all",
            small_div_size=3,
            suppress_aggregates=suppress_aggregates,
        )
        html_out = render_org_dashboard(
            fx["summary_full"],
            replacement_cost=fx["agg_full"]["replacement_cost"],
            band_tie_info=fx["tie_info"],
            build_time="2026-12-08T12:00:00Z",
        )
        return fx, html_out

    def test_catches_external_urls_csp_and_network_script_calls(self) -> None:
        from hr_insight.audit_html import audit_org_html

        fx, clean = self._base_clean_org_html()
        self.assertTrue(audit_org_html(clean, as_of=fx["as_of"]).passed)

        # Missing CSP
        no_csp = re.sub(r'<meta[^>]+Content-Security-Policy[^>]*>', "", clean, flags=re.IGNORECASE)
        res_csp = audit_org_html(no_csp, as_of=fx["as_of"])
        self.assertFalse(res_csp.passed)

        # External URLs in src / href / css url()
        for bad_snippet in (
            '<script src="https://evil.example.com/x.js"></script>',
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css">',
            '<img src="http://evil.example.com/pixel.png">',
            '<a href="//cdn.example.com/a">x</a>',
            "<style>body{background:url(https://evil.example.com/bg.png);}</style>",
        ):
            mutated = clean.replace("</body>", f"{bad_snippet}</body>")
            res = audit_org_html(mutated, as_of=fx["as_of"])
            self.assertFalse(res.passed, msg=f"Failed to catch external URL: {bad_snippet}")

        # Forbidden script calls: fetch(, XMLHttpRequest, WebSocket, import(
        for bad_js in (
            "fetch('x')",
            "new XMLHttpRequest()",
            "new WebSocket('ws://localhost')",
            "import('./evil.js')",
        ):
            mutated = clean.replace("</script>\n</body>", f"; {bad_js};</script>\n</body>")
            if mutated == clean:
                mutated = clean.replace("</body>", f"<script>{bad_js}</script></body>")
            res = audit_org_html(mutated, as_of=fx["as_of"])
            self.assertFalse(res.passed, msg=f"Failed to catch network API: {bad_js}")

    def test_catches_identifiers_hard_drop_and_audit_only_or_person_json(self) -> None:
        from hr_insight.audit_html import audit_org_html

        fx, clean = self._base_clean_org_html()

        # Employee ID and Name leakage (case-insensitive)
        res_id = audit_org_html(
            clean.replace("</body>", "<p>Leak e001</p></body>"),
            as_of=fx["as_of"],
            forbidden_identifiers=["E001", "홍길동"],
        )
        self.assertFalse(res_id.passed)

        res_name = audit_org_html(
            clean.replace("</body>", "<p>Leak 홍길동</p></body>"),
            as_of=fx["as_of"],
            forbidden_identifiers=["E001", "홍길동"],
        )
        self.assertFalse(res_name.passed)

        # hard_drop values: valid RRN, email, phone, address
        for pii in (
            "900101-1234567",
            "leaked.user@company.co.kr",
            "010-1234-5678",
            "서울특별시 강남구 테헤란로 123",
        ):
            res_pii = audit_org_html(
                clean.replace("</body>", f"<p>{pii}</p></body>"),
                as_of=fx["as_of"],
            )
            self.assertFalse(res_pii.passed, msg=f"Failed to catch hard_drop PII: {pii}")

        # audit_only and per-person fields in embedded JSON
        base_data = _extract_embedded_json(clean)
        for bad_key, bad_val in (
            ("fairness_audit", {"sex": {}}),
            ("sex", "M"),
            ("birth_date", "1990-01-01"),
            ("age", 34),
            ("nationality", "KR"),
            ("marital_status", "single"),
            ("residence_district", "강남구"),
            ("sick_days", 2),
            ("employee_id", "X99"),
            ("employee_records", []),
            ("name", "Leak"),
        ):
            mut_data = copy.deepcopy(base_data)
            mut_data[bad_key] = bad_val
            mut_html = _replace_embedded_json(clean, mut_data)
            res = audit_org_html(mut_html, as_of=fx["as_of"])
            self.assertFalse(res.passed, msg=f"Failed to catch forbidden JSON key: {bad_key}")

    def test_independently_catches_suppression_and_post_as_of_violations(self) -> None:
        from hr_insight.audit_html import audit_org_html

        fx, clean = self._base_clean_org_html()
        base_data = _extract_embedded_json(clean)

        # 1. Small cell < 5 in 1D slice
        m1 = copy.deepcopy(base_data)
        m1["slices_1d"]["division"][0]["suppressed"] = False
        m1["slices_1d"]["division"][0]["count"] = 3
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m1), as_of=fx["as_of"]).passed)

        # 2. Single hidden division (recoverable from org total!)
        m2 = copy.deepcopy(base_data)
        for d in m2["slices_1d"]["division"]:
            if d["key"] == "DivMed":
                d["suppressed"] = False
                d["count"] = 20
                d["band_counts"] = {"High": 2, "Medium": 6, "Low": 12}
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m2), as_of=fx["as_of"]).passed)

        # 3. Recoverable hidden team under DivMed / DivSmall hierarchy
        m3 = copy.deepcopy(base_data)
        for t in m3["slices_1d"]["org_unit"]:
            if t["division_name"] == "DivMed":
                t["suppressed"] = False
                t["count"] = 10
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m3), as_of=fx["as_of"]).passed)

        # 4. Single hidden cell in 2D row
        m4 = copy.deepcopy(base_data)
        tbl = m4["slices_2d_division"]["division_x_grade"]
        # Unsuppress all cells in DivBig except one cell
        divbig_cells = [c for c in tbl["cells"] if c["row"] == "DivBig"]
        for idx, c in enumerate(divbig_cells):
            if idx == 0:
                c["suppressed"] = True
                c["count"] = None
            else:
                c["suppressed"] = False
                c["count"] = 10
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m4), as_of=fx["as_of"]).passed)

        # 5. Band count n - c < 5 violation
        m5 = copy.deepcopy(base_data)
        div_big = next(d for d in m5["slices_1d"]["division"] if d["key"] == "DivBig")
        div_big["band_counts"] = {"High": 5, "Medium": 5, "Low": 27}  # 30 - 27 = 3 < 5
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m5), as_of=fx["as_of"]).passed)

        # 6. Replacement cost single hidden division (recoverable!)
        m6 = copy.deepcopy(base_data)
        for d in m6["replacement_cost"]["divisions"]:
            if d["division_name"] == "DivMed":
                d["suppressed"] = False
                d["cost_base_krw"] = 10_000_000
                d["salaried_count"] = 20
                d["scored_count"] = 20
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m6), as_of=fx["as_of"]).passed)

        # 7. Suppressed team leaked into funnel_plot.teams
        m7 = copy.deepcopy(base_data)
        m7["funnel_plot"]["teams"].append(
            {
                "division_name": "DivSmall",
                "org_unit_name": "SmallTeam",
                "n": 3,
                "expected_exits": 0.4,
                "expected_exit_rate": 0.13,
                "ci_low": 0.0,
                "ci_high": 2.0,
            }
        )
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m7), as_of=fx["as_of"]).passed)

        # 8. Post-as_of date in embedded JSON
        m8 = copy.deepcopy(base_data)
        m8["leaked_future_event"] = "2026-05-01"
        self.assertFalse(audit_org_html(_replace_embedded_json(clean, m8), as_of=fx["as_of"]).passed)

        # Future contract_end* and build_time MUST be allowed
        m9 = copy.deepcopy(base_data)
        m9["contract_end_date"] = "2026-06-30"
        m9["build_time"] = "2026-12-08T12:00:00Z"
        self.assertTrue(audit_org_html(_replace_embedded_json(clean, m9), as_of=fx["as_of"]).passed)

    def test_fallback_audit_rejects_risk_bands_funnel_or_cost(self) -> None:
        from hr_insight.audit_html import audit_org_html
        from hr_insight.render import render_fallback_dashboard

        fx = _build_rendered_fixtures(include_salaries="all", small_div_size=3)
        fb_html = render_fallback_dashboard(fx["summary_fb"], build_time="2026-12-08T12:00:00Z")
        self.assertTrue(audit_org_html(fb_html, as_of=fx["as_of"], fallback_mode=True).passed)

        base = _extract_embedded_json(fb_html)
        for bad_key, bad_val in (
            ("funnel_plot", {"org_rate": 0.1, "teams": []}),
            ("replacement_cost", {"available": True}),
            ("driver_themes", []),
        ):
            mut = copy.deepcopy(base)
            mut[bad_key] = bad_val
            self.assertFalse(
                audit_org_html(_replace_embedded_json(fb_html, mut), as_of=fx["as_of"], fallback_mode=True).passed
            )

        mut_band = copy.deepcopy(base)
        mut_band["key_counts"]["band_counts"] = {"High": 5, "Medium": 10, "Low": 38}
        self.assertFalse(
            audit_org_html(_replace_embedded_json(fb_html, mut_band), as_of=fx["as_of"], fallback_mode=True).passed
        )


class TestCliBuildRenderOrgAuditHtmlE2E(unittest.TestCase):
    """End-to-end CLI tests for run.py build, render-org, and audit-html (atomic & fallback)."""

    def test_build_render_org_audit_html_full_e2e_and_determinism(self) -> None:
        xlsx_bytes, secrets = _make_e2e_workbook_bytes(
            as_of_str="2026-04-30",
            include_salaries=True,
            include_xss_division=True,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            wb_path = tmp_dir / "synthetic_e2e.xlsx"
            wb_path.write_bytes(xlsx_bytes)

            exclude_path = tmp_dir / "exclude.txt"
            exclude_path.write_text("# objecting employee\nSYN_OBJ\n", encoding="utf-8")

            out1 = tmp_dir / "out1"
            out2 = tmp_dir / "out2"
            state_dir = tmp_dir / "state"

            # 1. --hr-file without --purpose must exit 2
            proc_no_purpose = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(wb_path),
                    "--as-of",
                    "2026-04-30",
                    "--annual-rate",
                    "0.15",
                    "--out",
                    str(out1),
                    "--hr-file",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_no_purpose.returncode, 2, msg=proc_no_purpose.stdout + proc_no_purpose.stderr)

            # 2. Mismatched --as-of must exit 2
            proc_bad_asof = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(wb_path),
                    "--as-of",
                    "2026-05-15",
                    "--annual-rate",
                    "0.15",
                    "--out",
                    str(out1),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_bad_asof.returncode, 2, msg=proc_bad_asof.stdout + proc_bad_asof.stderr)

            # 3. Full E2E build twice -> identical canonical SHA-256 hashes
            cmd_base = [
                sys.executable,
                "-I",
                str(RUN_PY),
                "build",
                "--input",
                str(wb_path),
                "--as-of",
                "2026-04-30",
                "--annual-rate",
                "0.15",
                "--exclude-ids",
                str(exclude_path),
                "--hr-file",
                "--purpose",
                "조기 지원 및 일대일 면담 계획",
                "--state-dir",
                str(state_dir),
            ]
            p1 = subprocess.run(cmd_base + ["--out", str(out1)], capture_output=True, text=True, check=False)
            self.assertEqual(p1.returncode, 0, msg=p1.stdout + p1.stderr)
            res1 = json.loads(p1.stdout)
            self.assertEqual(res1["status"], "ok")
            self.assertEqual(res1["counts"]["excluded_objector_count"], 1)
            self.assertEqual(res1["counts"]["on_leave_count"], 1)
            self.assertEqual(res1["counts"]["active_employees"], 33)
            self.assertTrue(res1["hr_file_generated"])

            # Stdout must NEVER leak employee IDs or names
            for secret in secrets:
                self.assertNotIn(secret, p1.stdout)

            p2 = subprocess.run(cmd_base + ["--out", str(out2)], capture_output=True, text=True, check=False)
            self.assertEqual(p2.returncode, 0, msg=p2.stdout + p2.stderr)
            res2 = json.loads(p2.stdout)

            self.assertEqual(res1["canonical_sha256"]["safe_summary"], res2["canonical_sha256"]["safe_summary"])
            self.assertEqual(res1["canonical_sha256"]["hr_payload"], res2["canonical_sha256"]["hr_payload"])

            org_html_path = Path(res1["paths"]["org_html"])
            hr_html_path = Path(res1["paths"]["hr_html"])
            safe_summary_path = Path(res1["paths"]["safe_summary"])
            self.assertTrue(org_html_path.is_file())
            self.assertTrue(hr_html_path.is_file())
            self.assertTrue(safe_summary_path.is_file())

            # Excluded objector and on-leave employee must appear nowhere in HR-only HTML either
            hr_text = hr_html_path.read_text(encoding="utf-8")
            self.assertNotIn("SYN_OBJ", hr_text)
            self.assertNotIn("거부자_테스트", hr_text)
            self.assertNotIn("SYN_LEAVE", hr_text)
            self.assertNotIn("휴직자_테스트", hr_text)

            # XSS division in org HTML must be escaped & audit-html must pass (exit 0)
            org_text = org_html_path.read_text(encoding="utf-8")
            self.assertNotIn("<script>alert(1)</script>", org_text)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", org_text)

            p_audit_ok = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "audit-html", str(org_html_path), "--as-of", "2026-04-30"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_audit_ok.returncode, 0, msg=p_audit_ok.stdout + p_audit_ok.stderr)

            # 4. render-org: failed narrative exits 4 and leaves both --out and in-place target untouched!
            bad_nar = tmp_dir / "bad_nar.txt"
            bad_nar.write_text("2026-04-30 기준 재직 인원은 999명입니다.", encoding="utf-8")
            target_out = tmp_dir / "final-org.html"
            orig_bytes_before = org_html_path.read_bytes()

            p_nar_fail = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "render-org",
                    "--org-html",
                    str(org_html_path),
                    "--safe-summary",
                    str(safe_summary_path),
                    "--narrative",
                    str(bad_nar),
                    "--out",
                    str(target_out),
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_nar_fail.returncode, 4)
            self.assertFalse(target_out.exists(), "Exit 4 must leave ZERO file at target path")

            # In-place render-org failure must preserve original org-dashboard.html byte-for-byte
            p_inplace_fail = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "render-org",
                    "--org-html",
                    str(org_html_path),
                    "--safe-summary",
                    str(safe_summary_path),
                    "--narrative",
                    str(bad_nar),
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_inplace_fail.returncode, 4)
            self.assertEqual(org_html_path.read_bytes(), orig_bytes_before)

            # 5. build atomic exit 4 check: a single PII cell in a non-hard_drop column (division_name)
            # fails post-build audit and leaves ZERO files in --out!
            pii_wb_bytes = _build_synthetic_xlsx_bytes(
                [
                    (
                        "employees_current",
                        [
                            "employee_id",
                            "as_of",
                            "name",
                            "division_name",
                            "org_unit_name",
                            "employment_status",
                            "tenure_years",
                        ],
                        [
                            [
                                f"P{i:03d}",
                                "2026-04-30",
                                f"인원_{i:03d}",
                                "leak.person@company.co.kr" if i <= 5 else "CleanDiv",
                                "TeamA" if i <= 5 else "TeamB",
                                "재직",
                                2.0,
                            ]
                            for i in range(1, 21)
                        ],
                    )
                ]
            )
            pii_wb_path = tmp_dir / "pii_leak.xlsx"
            pii_wb_path.write_bytes(pii_wb_bytes)
            out_atomic = tmp_dir / "out_atomic_fail"
            p_build_fail = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(pii_wb_path),
                    "--as-of",
                    "2026-04-30",
                    "--annual-rate",
                    "0.15",
                    "--out",
                    str(out_atomic),
                    "--hr-file",
                    "--purpose",
                    "atomic safety check",
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_build_fail.returncode, 4, msg=p_build_fail.stdout + p_build_fail.stderr)
            self.assertFalse((out_atomic / "org-dashboard.html").exists())
            self.assertFalse((out_atomic / "safe_summary.json").exists())
            self.assertFalse((out_atomic / "hr-local-dashboard.html").exists())
            self.assertFalse((out_atomic / "build-meta.json").exists())

            # Valid narrative succeeds and updates audit log with final SHA-256
            good_nar = tmp_dir / "good_nar.txt"
            good_nar.write_text(
                "2026-04-30 기준 재직 분석 대상은 33명이며 휴직 제외 인원은 1명입니다. <script>alert(2)</script>",
                encoding="utf-8",
            )
            p_nar_ok = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "render-org",
                    "--org-html",
                    str(org_html_path),
                    "--safe-summary",
                    str(safe_summary_path),
                    "--narrative",
                    str(good_nar),
                    "--out",
                    str(target_out),
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_nar_ok.returncode, 0, msg=p_nar_ok.stdout + p_nar_ok.stderr)
            self.assertTrue(target_out.is_file())
            nar_res = json.loads(p_nar_ok.stdout)
            final_sha = hashlib.sha256(target_out.read_bytes()).hexdigest()
            self.assertEqual(nar_res["org_html_sha256"], final_sha)

            # Tamper final-org.html -> audit-html exits 4; render-org on tampered HTML leaves --out non-existent!
            tampered_html = tmp_dir / "tampered-org.html"
            tampered_html.write_text(
                org_text.replace("</body>", '<script src="https://evil.test/x.js"></script></body>'),
                encoding="utf-8",
            )
            p_audit_bad = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "audit-html", str(tampered_html)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_audit_bad.returncode, 4)

            tampered_out = tmp_dir / "tampered-out.html"
            p_render_tampered = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "render-org",
                    "--org-html",
                    str(tampered_html),
                    "--safe-summary",
                    str(safe_summary_path),
                    "--narrative",
                    str(good_nar),
                    "--out",
                    str(tampered_out),
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_render_tampered.returncode, 4)
            self.assertFalse(tampered_out.exists(), "Failed audit inside render-org must leave zero file")

            # Verify audit log integrity & 0600 permissions
            from hr_insight.auditlog import resolve_audit_log_path, verify_audit_log

            log_path = resolve_audit_log_path(state_dir)
            self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)
            entries = verify_audit_log(state_dir)
            actions = [e["action"] for e in entries]
            self.assertIn("build", actions)
            self.assertIn("hr-file", actions)
            self.assertIn("render-org", actions)

    def test_build_fallback_mode_and_dev_mode_e2e(self) -> None:
        xlsx_bytes, _ = _make_e2e_workbook_bytes(as_of_str="2026-04-30", include_salaries=True)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            wb_path = tmp_dir / "e2e.xlsx"
            wb_path.write_bytes(xlsx_bytes)

            # Create holdout-result marked failed referencing real frozen model SHA
            holdout_data = json.loads(HOLDOUT_RESULT_PATH.read_text(encoding="utf-8"))
            failed_result = {
                **holdout_data,
                "status": "failed",
                "halt_release": False,
            }
            failed_result_path = tmp_dir / "holdout-failed.json"
            failed_result_path.write_text(json.dumps(failed_result), encoding="utf-8")

            out_fb = tmp_dir / "out_fb"
            state_dir = tmp_dir / "state"
            p_fb = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(wb_path),
                    "--as-of",
                    "2026-04-30",
                    "--annual-rate",
                    "0.15",
                    "--holdout-result",
                    str(failed_result_path),
                    "--out",
                    str(out_fb),
                    "--state-dir",
                    str(state_dir),
                    "--hr-file",
                    "--purpose",
                    "fallback test",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fb.returncode, 0, msg=p_fb.stdout + p_fb.stderr)
            res_fb = json.loads(p_fb.stdout)
            self.assertTrue(res_fb["fallback_mode"])
            self.assertFalse(res_fb["hr_file_generated"])
            self.assertIsNotNone(res_fb["hr_file_skipped_reason"])
            self.assertIsNone(res_fb["paths"]["hr_html"])
            self.assertFalse((out_fb / "hr-local-dashboard.html").exists())

            fb_org_html = Path(res_fb["paths"]["org_html"])
            self.assertIn("모델 미사용", fb_org_html.read_text(encoding="utf-8"))

            p_audit_fb = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "audit-html",
                    str(fb_org_html),
                    "--as-of",
                    "2026-04-30",
                    "--fallback",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_audit_fb.returncode, 0, msg=p_audit_fb.stdout + p_audit_fb.stderr)

            # Dev mode without holdout-result requires --dev
            missing_res = tmp_dir / "nonexistent-holdout.json"
            out_dev = tmp_dir / "out_dev"
            p_no_dev = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(wb_path),
                    "--as-of",
                    "2026-04-30",
                    "--annual-rate",
                    "0.15",
                    "--holdout-result",
                    str(missing_res),
                    "--out",
                    str(out_dev),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_no_dev.returncode, 2)

            p_dev = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(RUN_PY),
                    "build",
                    "--input",
                    str(wb_path),
                    "--as-of",
                    "2026-04-30",
                    "--annual-rate",
                    "0.15",
                    "--holdout-result",
                    str(missing_res),
                    "--dev",
                    "--out",
                    str(out_dev),
                    "--state-dir",
                    str(state_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dev.returncode, 0, msg=p_dev.stdout + p_dev.stderr)
            dev_html = (out_dev / "org-dashboard.html").read_text(encoding="utf-8")
            self.assertIn("미검증 (--dev)", dev_html)


if __name__ == "__main__":
    unittest.main()
