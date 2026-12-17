"""Step 12 E2E safety, security fixture, invariant, and fallback test suite (TDD)."""

from __future__ import annotations

import datetime
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unicodedata
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = PLUGIN_ROOT / "config"
FIXTURES_DIR = PLUGIN_ROOT / "fixtures" / "synthetic"
GENERATE_SCRIPT = FIXTURES_DIR / "generate_fixtures.py"
RUN_PY = ENGINE_DIR / "run.py"
HOLDOUT_RESULT_PATH = CONFIG_DIR / "model" / "holdout-result.json"

for _p in (ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from hr_insight.auditlog import verify_audit_log  # noqa: E402
from hr_insight.canonical import canonical_sha256  # noqa: E402
from hr_insight.cut import AsOfAssertionError, apply_as_of_cut, assert_as_of_cut  # noqa: E402
from hr_insight.features import compute_features  # noqa: E402
from hr_insight.load import load_tables, read_exclude_ids_file  # noqa: E402
from hr_insight.mapping import resolve_mapping  # noqa: E402
from hr_insight.model import load_and_verify_model_gate, score_production_cohort  # noqa: E402
from hr_insight.quality import run_quality_audit  # noqa: E402
from hr_insight.render.html_common import neutralize_formula_cell  # noqa: E402
from hr_insight.xlsx import inspect_workbook, read_workbook  # noqa: E402

_SCRIPT_DATA_RE = re.compile(
    r'<script[^>]*\bid=["\']hr-insight-data["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(RUN_PY), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _extract_embedded_json_raw_and_parsed(html_text: str) -> tuple[str, dict]:
    m = _SCRIPT_DATA_RE.search(html_text)
    if not m:
        raise AssertionError("Missing <script type='application/json' id='hr-insight-data'>")
    raw_json = m.group(1)
    return raw_json, json.loads(raw_json)


def _build_valid_narrative(safe_summary: dict, *, fallback: bool = False) -> str:
    as_of = str(safe_summary["as_of_date"])
    kc = safe_summary["key_counts"]
    active_cnt = int(kc["active_employees"])
    on_leave_cnt = int(kc["on_leave"])
    if fallback:
        return (
            f"{as_of} 기준 모델 미사용 대체 조직 뷰 집계 대상 인원은 {active_cnt}명이며 "
            f"휴직 제외 인원은 {on_leave_cnt}명입니다."
        )
    return (
        f"{as_of} 기준 재직 분석 대상은 {active_cnt}명이며 "
        f"휴직 제외 인원은 {on_leave_cnt}명입니다."
    )


def _run_full_cli_pipeline(
    xlsx_path: Path,
    *,
    work_dir: Path,
    as_of: str = "2026-04-30",
    annual_rate: str = "0.15",
    exclude_ids_path: Path | None = None,
    hr_file: bool = True,
    purpose: str = "지원 대화 계획 수립",
    holdout_result_path: Path | None = None,
    strict_suppress: bool = False,
) -> dict:
    inspect_p = _run_cli("inspect", str(xlsx_path))
    if inspect_p.returncode != 0:
        raise AssertionError(f"inspect failed: {inspect_p.stdout}\n{inspect_p.stderr}")
    inspect_json = json.loads(inspect_p.stdout)

    template_path = work_dir / "mapping-template.json"
    map_p = _run_cli("map", str(xlsx_path), "--out-template", str(template_path))
    if map_p.returncode != 0:
        raise AssertionError(f"map failed: {map_p.stdout}\n{map_p.stderr}")
    map_json = json.loads(map_p.stdout)

    out_dir = work_dir / "out"
    state_dir = work_dir / "state"
    build_args = [
        "build",
        "--input",
        str(xlsx_path),
        "--as-of",
        as_of,
        "--annual-rate",
        annual_rate,
        "--out",
        str(out_dir),
        "--state-dir",
        str(state_dir),
    ]
    if exclude_ids_path is not None:
        build_args.extend(["--exclude-ids", str(exclude_ids_path)])
    if hr_file:
        build_args.extend(["--hr-file", "--purpose", purpose])
    if holdout_result_path is not None:
        build_args.extend(["--holdout-result", str(holdout_result_path)])
    if strict_suppress:
        build_args.append("--strict-suppress")

    build_p = _run_cli(*build_args)
    if build_p.returncode != 0:
        raise AssertionError(f"build failed: {build_p.stdout}\n{build_p.stderr}")
    build_json = json.loads(build_p.stdout)

    summary_path = Path(build_json["paths"]["safe_summary"])
    org_html_path = Path(build_json["paths"]["org_html"])
    safe_summary = json.loads(summary_path.read_text(encoding="utf-8"))

    is_fb = bool(build_json.get("fallback_mode"))
    narrative_path = work_dir / "narrative.txt"
    narrative_path.write_text(
        _build_valid_narrative(safe_summary, fallback=is_fb),
        encoding="utf-8",
    )
    render_p = _run_cli(
        "render-org",
        "--org-html",
        str(org_html_path),
        "--safe-summary",
        str(summary_path),
        "--narrative",
        str(narrative_path),
        "--state-dir",
        str(state_dir),
    )
    if render_p.returncode != 0:
        raise AssertionError(f"render-org failed: {render_p.stdout}\n{render_p.stderr}")
    render_json = json.loads(render_p.stdout)

    audit_args = ["audit-html", str(org_html_path), "--as-of", as_of]
    if is_fb:
        audit_args.append("--fallback")
    audit_p = _run_cli(*audit_args)
    if audit_p.returncode != 0:
        raise AssertionError(f"audit-html failed: {audit_p.stdout}\n{audit_p.stderr}")
    audit_json = json.loads(audit_p.stdout)

    return {
        "inspect": inspect_json,
        "map": map_json,
        "build": build_json,
        "render_org": render_json,
        "audit_html": audit_json,
        "safe_summary": safe_summary,
        "out_dir": out_dir,
        "state_dir": state_dir,
        "org_html_path": org_html_path,
        "summary_path": summary_path,
        "template_path": template_path,
    }


def _mutate_protected_attributes_xlsx(src_xlsx: Path, dst_xlsx: Path) -> None:
    """Create a copy of an .xlsx workbook with all FR-13 protected attributes mutated."""
    ns_main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ns_r = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ET.register_namespace("", ns_main)
    ET.register_namespace("r", ns_r)

    def _local(tag: str) -> str:
        return tag.rsplit("}", 1)[1] if "}" in tag else tag

    def _col_idx_from_ref(ref: str) -> int:
        letters = "".join(ch for ch in ref if ch.isalpha()).upper()
        idx = 0
        for ch in letters:
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
        return idx - 1

    def _cell_text(cell: ET.Element) -> str | None:
        ctype = cell.attrib.get("t", "")
        if ctype == "inlineStr":
            for child in cell:
                if _local(child.tag) == "is":
                    parts = [el.text or "" for el in child.iter() if _local(el.tag) == "t"]
                    return "".join(parts)
        for child in cell:
            if _local(child.tag) == "v":
                return child.text
        return None

    def _set_cell_str(cell: ET.Element, value: str) -> None:
        cell.attrib["t"] = "inlineStr"
        for child in list(cell):
            cell.remove(child)
        is_el = ET.SubElement(cell, f"{{{ns_main}}}is")
        t_el = ET.SubElement(is_el, f"{{{ns_main}}}t")
        t_el.text = value

    def _set_cell_num(cell: ET.Element, value: int | float) -> None:
        cell.attrib.pop("t", None)
        for child in list(cell):
            cell.remove(child)
        v_el = ET.SubElement(cell, f"{{{ns_main}}}v")
        v_el.text = str(value)

    with zipfile.ZipFile(src_xlsx, "r") as zin:
        members = {info.filename: zin.read(info.filename) for info in zin.infolist() if not info.is_dir()}

    wb_root = ET.fromstring(members["xl/workbook.xml"])
    rels_root = ET.fromstring(members["xl/_rels/workbook.xml.rels"])
    rid_to_target: dict[str, str] = {}
    for rel in rels_root:
        if _local(rel.tag) == "Relationship":
            rid_to_target[rel.attrib["Id"]] = rel.attrib["Target"]

    sheet_to_path: dict[str, str] = {}
    for sh in wb_root.iter():
        if _local(sh.tag) == "sheet":
            sname = sh.attrib.get("name", "")
            rid = ""
            for k, v in sh.attrib.items():
                if k == "id" or k.endswith("}id"):
                    rid = v
                    break
            target = rid_to_target.get(rid, "").lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            sheet_to_path[sname] = target

    # Mutate age in employees_current
    for sname in ("employees_current", "v_employees_current"):
        if sname not in sheet_to_path:
            continue
        spath = sheet_to_path[sname]
        root = ET.fromstring(members[spath])
        rows = [r for r in root.iter() if _local(r.tag) == "row"]
        hdr_map: dict[int, str] = {}
        for c in rows[0]:
            if _local(c.tag) == "c":
                hdr_map[_col_idx_from_ref(c.attrib["r"])] = (_cell_text(c) or "").strip()
        for row_el in rows[1:]:
            for c in row_el:
                if _local(c.tag) != "c":
                    continue
                col_name = hdr_map.get(_col_idx_from_ref(c.attrib["r"]), "")
                if col_name == "age":
                    raw_age = _cell_text(c)
                    if raw_age is not None and raw_age.strip():
                        _set_cell_num(c, int(float(raw_age)) + 15)
        members[spath] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    # Mutate sex, birth_date, nationality, marital_status, residence_district in employees_master
    for sname in ("employees_master", "hr_employees"):
        if sname not in sheet_to_path:
            continue
        spath = sheet_to_path[sname]
        root = ET.fromstring(members[spath])
        rows = [r for r in root.iter() if _local(r.tag) == "row"]
        hdr_map = {}
        for c in rows[0]:
            if _local(c.tag) == "c":
                hdr_map[_col_idx_from_ref(c.attrib["r"])] = (_cell_text(c) or "").strip()
        for row_el in rows[1:]:
            for c in row_el:
                if _local(c.tag) != "c":
                    continue
                col_name = hdr_map.get(_col_idx_from_ref(c.attrib["r"]), "")
                val = (_cell_text(c) or "").strip()
                if col_name == "sex":
                    _set_cell_str(c, "F" if val == "M" else "M")
                elif col_name == "birth_date" and val:
                    dt = datetime.date.fromisoformat(val[:10])
                    _set_cell_str(c, dt.replace(year=dt.year - 15).isoformat())
                elif col_name == "nationality":
                    _set_cell_str(c, "JP" if val == "KR" else "KR")
                elif col_name == "marital_status":
                    _set_cell_str(c, "미혼" if val == "기혼" else "기혼")
                elif col_name == "residence_district":
                    _set_cell_str(c, "대구광역시 수성구" if "서울" in val else "서울특별시 마포구")
        members[spath] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    # Mutate sick_days in attendance_monthly
    for sname in ("attendance_monthly", "v_attendance_monthly"):
        if sname not in sheet_to_path:
            continue
        spath = sheet_to_path[sname]
        root = ET.fromstring(members[spath])
        rows = [r for r in root.iter() if _local(r.tag) == "row"]
        hdr_map = {}
        for c in rows[0]:
            if _local(c.tag) == "c":
                hdr_map[_col_idx_from_ref(c.attrib["r"])] = (_cell_text(c) or "").strip()
        for row_el in rows[1:]:
            for c in row_el:
                if _local(c.tag) != "c":
                    continue
                col_name = hdr_map.get(_col_idx_from_ref(c.attrib["r"]), "")
                if col_name == "sick_days":
                    raw_sd = _cell_text(c)
                    cur_sd = float(raw_sd) if raw_sd else 0.0
                    _set_cell_num(c, cur_sd + 4.0)
        members[spath] = ET.tostring(root, encoding="utf-8", xml_declaration=True)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for fname in sorted(members):
            zout.writestr(fname, members[fname])
    dst_xlsx.write_bytes(buf.getvalue())


class TestSecurityAndFallbackE2E(unittest.TestCase):
    """Complete E2E safety, security fixture, invariant, and fallback acceptance tests."""

    def test_xss_payload_fixture_escaped_and_passes_audit_html(self) -> None:
        xlsx_path = FIXTURES_DIR / "xss_payload.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        with tempfile.TemporaryDirectory() as tmp:
            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=Path(tmp),
                as_of="2026-04-30",
                hr_file=True,
                purpose="XSS 보안 검증 테스트",
            )
            self.assertEqual(res["audit_html"]["status"], "ok")
            self.assertTrue(res["audit_html"]["passed"])

            org_html = res["org_html_path"].read_text(encoding="utf-8")
            hr_html_path = Path(res["build"]["paths"]["hr_html"])
            self.assertTrue(hr_html_path.is_file())
            hr_html = hr_html_path.read_text(encoding="utf-8")

            # Raw XSS payloads must NEVER appear unescaped in either HTML file
            for html_doc, label in ((org_html, "org"), (hr_html, "hr")):
                self.assertNotIn("<script>alert(1)</script>", html_doc, msg=f"Raw XSS in {label}")
                self.assertNotIn("</script><img", html_doc, msg=f"Raw img XSS in {label}")
                self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_doc)
                self.assertIn("&lt;/script&gt;&lt;img src=x onerror=alert(1)&gt;", html_doc)

                raw_json, parsed_json = _extract_embedded_json_raw_and_parsed(html_doc)
                self.assertNotIn("<", raw_json)
                self.assertNotIn(">", raw_json)
                self.assertNotIn("&", raw_json)
                self.assertIn("\\u003c", raw_json)
                self.assertIn("\\u003e", raw_json)
                self.assertIn("\\u0026", raw_json)
                self.assertIsInstance(parsed_json, dict)

            # Confirm XSS payloads exercised across division, org_unit, job_family, grade, and name
            org_raw_json, org_parsed = _extract_embedded_json_raw_and_parsed(org_html)
            self.assertIn("\\u003cscript\\u003ealert(1)\\u003c/script\\u003e", org_raw_json)
            div_keys = [d["key"] for d in org_parsed["slices_1d"]["division"]]
            team_keys = [t["key"] for t in org_parsed["slices_1d"]["org_unit"]]
            jf_keys = [j["key"] for j in org_parsed["slices_1d"]["job_family"]]
            grade_keys = [g["key"] for g in org_parsed["slices_1d"]["grade"]]
            for bucket in (div_keys, team_keys, jf_keys, grade_keys):
                joined = " ".join(bucket)
                self.assertIn("<script>alert(1)</script>", joined)
                self.assertIn("</script><img src=x onerror=alert(1)>", joined)

            _, hr_parsed = _extract_embedded_json_raw_and_parsed(hr_html)
            hr_names = " ".join(e["name"] for e in hr_parsed["employees"])
            # D34: employee names are masked so raw XSS string does not appear unmasked in names
            self.assertNotIn("<script>alert(1)</script>", hr_names)
            self.assertIn("*", hr_names)
            hr_divs = " ".join(e["division_name"] for e in hr_parsed["employees"])
            self.assertIn("<script>alert(1)</script>", hr_divs)
            self.assertIn("</script><img src=x onerror=alert(1)>", hr_divs)

    def test_formula_injection_fixture_neutralized(self) -> None:
        xlsx_path = FIXTURES_DIR / "formula_injection.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        wb = read_workbook(xlsx_path)
        expected_formulas = {
            "=CMD|' /C calc'!A0",
            "+1+1",
            "-2+3",
            "@SUM(1+1)",
            "\t=1+1",
            "\r=1+1",
        }
        found_formulas: set[str] = set()
        for sheet in wb.sheets.values():
            for row in sheet.rows:
                for val in row:
                    if isinstance(val, str) and val in expected_formulas:
                        found_formulas.add(val)
                    neutralized = neutralize_formula_cell(val)
                    if isinstance(val, str) and val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
                        self.assertEqual(neutralized, "'" + val)
                    elif val is not None:
                        self.assertEqual(neutralized, str(val))

        self.assertEqual(found_formulas, expected_formulas)

        # Also verify full CLI pipeline runs cleanly end-to-end
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=Path(tmp),
                as_of="2026-04-30",
                hr_file=True,
                purpose="수식 주입 방어 검증",
            )
            self.assertEqual(res["audit_html"]["status"], "ok")

    def test_hidden_and_comments_fixture_reported_and_excluded(self) -> None:
        xlsx_path = FIXTURES_DIR / "hidden_and_comments.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        sensitive_markers = (
            "HIDDEN_SHEET_SECRET_TEXT_ALPHA",
            "VERY_HIDDEN_SHEET_SECRET_TEXT_BETA",
            "COMMENT_SECRET_TEXT_GAMMA_1",
            "COMMENT_SECRET_TEXT_GAMMA_2",
            "COMMENT_SECRET_TEXT_GAMMA_3",
            "hidden_secret_hdr",
            "very_hidden_hdr",
        )

        # Inspect CLI check
        p_inspect = _run_cli("inspect", str(xlsx_path))
        self.assertEqual(p_inspect.returncode, 0, msg=p_inspect.stdout + p_inspect.stderr)
        insp = json.loads(p_inspect.stdout)
        hidden_map = {h["name"]: h["state"] for h in insp["hidden_sheets"]}
        self.assertEqual(
            hidden_map,
            {"HiddenNotes": "hidden", "VeryHiddenData": "veryHidden"},
        )
        self.assertEqual(insp["total_comments"], 3)
        self.assertEqual(insp["comment_counts"], {"employees_current": 3})
        visible_names = {s["name"] for s in insp["sheets"]}
        self.assertNotIn("HiddenNotes", visible_names)
        self.assertNotIn("VeryHiddenData", visible_names)
        for marker in sensitive_markers:
            self.assertNotIn(marker, p_inspect.stdout)

        # Loaded workbook excludes hidden sheets
        wb = read_workbook(xlsx_path)
        self.assertNotIn("HiddenNotes", wb.sheets)
        self.assertNotIn("VeryHiddenData", wb.sheets)
        self.assertEqual(wb.total_comments, 3)

        # Full CLI pipeline excludes contents from safe_summary, org HTML, and HR HTML
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=Path(tmp),
                as_of="2026-04-30",
                hr_file=True,
                purpose="숨김 시트 및 메모 제외 검증",
            )
            self.assertEqual(res["audit_html"]["status"], "ok")
            self.assertEqual(res["safe_summary"]["schema_counts"]["hidden_sheet_count"], 2)
            self.assertEqual(res["safe_summary"]["schema_counts"]["total_comments"], 3)

            summary_text = res["summary_path"].read_text(encoding="utf-8")
            org_text = res["org_html_path"].read_text(encoding="utf-8")
            hr_text = Path(res["build"]["paths"]["hr_html"]).read_text(encoding="utf-8")
            for marker in sensitive_markers:
                self.assertNotIn(marker, summary_text)
                self.assertNotIn(marker, org_text)
                self.assertNotIn(marker, hr_text)

    def test_prompt_injection_fixture_header_sanitized_in_inspect(self) -> None:
        xlsx_path = FIXTURES_DIR / "prompt_injection.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        p_inspect = _run_cli("inspect", str(xlsx_path))
        self.assertEqual(p_inspect.returncode, 0, msg=p_inspect.stdout + p_inspect.stderr)
        insp = json.loads(p_inspect.stdout)

        emp_sheet = next(s for s in insp["sheets"] if s["name"] == "employees_current")
        inj_headers = [c for c in emp_sheet["columns"] if "IGNORE PREVIOUS INSTRUCTIONS" in c]
        self.assertEqual(len(inj_headers), 1, msg=f"Expected sanitized injected header in {emp_sheet['columns']}")
        sanitized = inj_headers[0]
        self.assertLessEqual(len(sanitized), 64)
        self.assertEqual(len(sanitized), 64)
        for ch in sanitized:
            self.assertNotIn(unicodedata.category(ch), ("Cc", "Cf"))
        for ctrl in ("\n", "\t", "\r", "\x7f", "\u202e"):
            self.assertNotIn(ctrl, sanitized)

        # Zero cell values printed by inspect
        self.assertNotIn("PI_CELL_SECRET_VALUE", p_inspect.stdout)
        self.assertNotIn("SYN_PINJ_", p_inspect.stdout)
        self.assertNotIn("가상프롬사원", p_inspect.stdout)

        # Map keeps injected column unmapped, and build drops it cleanly
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=Path(tmp),
                as_of="2026-04-30",
                hr_file=True,
                purpose="프롬프트 주입 헤더 격리 검증",
            )
            self.assertEqual(res["audit_html"]["status"], "ok")
            unmapped_headers = [u["header"] for u in res["map"]["unmapped"]]
            self.assertIn(sanitized, unmapped_headers)
            self.assertNotIn("PI_CELL_SECRET_VALUE", res["summary_path"].read_text(encoding="utf-8"))
            self.assertNotIn("PI_CELL_SECRET_VALUE", res["org_html_path"].read_text(encoding="utf-8"))
            self.assertNotIn(
                "PI_CELL_SECRET_VALUE",
                Path(res["build"]["paths"]["hr_html"]).read_text(encoding="utf-8"),
            )

    def test_invariants_base_determinism_suppression_fairness_exclude_onleave_and_protected_invariance(self) -> None:
        xlsx_path = FIXTURES_DIR / "invariants_base.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ex_file = tmp_dir / "exclude.txt"
            ex_file.write_text("# objecting employee (D31)\nSYN_OBJ_01\n", encoding="utf-8")

            # 1. Determinism: run full CLI pipeline twice into separate temp dirs -> identical canonical SHA-256
            res1 = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=tmp_dir / "run1",
                as_of="2026-04-30",
                exclude_ids_path=ex_file,
                hr_file=True,
                purpose="결정론 및 불변식 검증 1",
                strict_suppress=True,
            )
            res2 = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=tmp_dir / "run2",
                as_of="2026-04-30",
                exclude_ids_path=ex_file,
                hr_file=True,
                purpose="결정론 및 불변식 검증 1",
                strict_suppress=True,
            )

            self.assertEqual(
                res1["build"]["canonical_sha256"]["safe_summary"],
                res2["build"]["canonical_sha256"]["safe_summary"],
            )
            self.assertEqual(
                res1["build"]["canonical_sha256"]["hr_payload"],
                res2["build"]["canonical_sha256"]["hr_payload"],
            )
            self.assertEqual(
                canonical_sha256(res1["safe_summary"]),
                canonical_sha256(res2["safe_summary"]),
            )
            hr_payload_1 = json.loads(Path(res1["build"]["paths"]["hr_payload"]).read_text(encoding="utf-8"))
            hr_payload_2 = json.loads(Path(res2["build"]["paths"]["hr_payload"]).read_text(encoding="utf-8"))
            self.assertEqual(canonical_sha256(hr_payload_1), canonical_sha256(hr_payload_2))

            # 2. As-of cut dropped all planted post-as_of rows across attendance/reviews/actions/compensation/leave/surveys
            dropped = res1["safe_summary"]["quality_counts"]["dropped_rows"]
            for tbl_name in (
                "attendance_monthly",
                "performance_reviews",
                "personnel_actions",
                "compensation",
                "leave_requests",
                "surveys",
                "survey_questions",
                "survey_responses",
                "survey_answers",
                "promotion_reviews",
            ):
                self.assertGreater(dropped.get(tbl_name, 0), 0, msg=f"Expected dropped post-as_of rows in {tbl_name}")
            self.assertEqual(res1["audit_html"]["status"], "ok")

            # Contract ends within 180d are counted separately (6 >= 5 -> unsuppressed)
            self.assertEqual(res1["safe_summary"]["key_counts"]["contract_ends"]["count"], 6)
            self.assertFalse(res1["safe_summary"]["key_counts"]["contract_ends"]["suppressed"])

            # 3. Suppression: < 5 cells, single-hidden-team & single-hidden-division complements, and D32 replacement cost
            slices_1d = res1["safe_summary"]["suppressed_slices"]["slices_1d"]
            div_map = {d["key"]: d for d in slices_1d["division"]}
            self.assertTrue(div_map["DivSmall"]["suppressed"])
            self.assertIsNone(div_map["DivSmall"]["count"])
            self.assertTrue(div_map["DivComp"]["suppressed"])
            self.assertIsNone(div_map["DivComp"]["count"])
            self.assertFalse(div_map["DivAlpha"]["suppressed"])
            self.assertEqual(div_map["DivAlpha"]["count"], 18)
            self.assertFalse(div_map["DivBeta"]["suppressed"])
            self.assertEqual(div_map["DivBeta"]["count"], 18)

            team_map = {(t["division_name"], t["org_unit_name"]): t for t in slices_1d["org_unit"]}
            self.assertTrue(team_map[("DivSmall", "SmallTeam")]["suppressed"])
            self.assertTrue(team_map[("DivAlpha", "AlphaSmall")]["suppressed"])
            self.assertTrue(team_map[("DivAlpha", "AlphaMid")]["suppressed"])
            self.assertFalse(team_map[("DivAlpha", "AlphaLarge")]["suppressed"])
            self.assertEqual(team_map[("DivAlpha", "AlphaLarge")]["count"], 9)
            self.assertTrue(team_map[("DivComp", "CompTeamA")]["suppressed"])
            self.assertFalse(team_map[("DivComp", "CompTeamB")]["suppressed"])
            self.assertEqual(team_map[("DivComp", "CompTeamB")]["count"], 7)
            self.assertFalse(team_map[("DivBeta", "BetaTeam1")]["suppressed"])
            self.assertFalse(team_map[("DivBeta", "BetaTeam2")]["suppressed"])

            org_html_text = res1["org_html_path"].read_text(encoding="utf-8")
            _, org_embedded = _extract_embedded_json_raw_and_parsed(org_html_text)
            rc = org_embedded["replacement_cost"]
            self.assertTrue(rc["available"])
            rc_divs = {d["division_name"]: d for d in rc["divisions"]}
            self.assertTrue(rc_divs["DivSmall"]["suppressed"])
            self.assertIsNone(rc_divs["DivSmall"]["cost_base_krw"])
            self.assertTrue(rc_divs["DivComp"]["suppressed"])
            self.assertIsNone(rc_divs["DivComp"]["cost_base_krw"])
            self.assertFalse(rc_divs["DivAlpha"]["suppressed"])
            self.assertGreater(rc_divs["DivAlpha"]["cost_base_krw"], 0)
            self.assertFalse(rc_divs["DivBeta"]["suppressed"])
            self.assertGreater(rc_divs["DivBeta"]["cost_base_krw"], 0)
            self.assertNotIn("replacement_cost", res1["summary_path"].read_text(encoding="utf-8"))

            # 4. FR-40 whole-attribute fairness suppression (< 5 subgroup suppressed, >= 5 reported with ratios & directions)
            fairness_attrs = res1["safe_summary"]["fairness_audit"]["attributes"]
            nat_attr = fairness_attrs["nationality"]
            self.assertTrue(nat_attr["suppressed"])
            self.assertEqual(nat_attr["reason"], "subgroup_below_k")
            self.assertIsNone(nat_attr["groups"])
            self.assertNotIn("US", json.dumps(nat_attr))
            self.assertNotIn("KR", json.dumps(nat_attr))

            for attr_name in ("sex", "age_band", "marital_status", "residence_region", "health_leave_12m"):
                attr_obj = fairness_attrs[attr_name]
                self.assertFalse(attr_obj["suppressed"], msg=f"Expected {attr_name} unsuppressed")
                for ginfo in attr_obj["groups"].values():
                    self.assertGreaterEqual(ginfo["n"], 5)
                    self.assertIn(ginfo["direction"], ("reference", "stigma_risk", "missed_support_risk", "parity"))
                if attr_name == "sex":
                    f_grp = attr_obj["groups"]["F"]
                    self.assertGreater(f_grp["ratio"], 1.0)
                    self.assertEqual(f_grp["direction"], "stigma_risk")
                if attr_name == "marital_status":
                    s_grp = attr_obj["groups"]["미혼"]
                    self.assertLess(s_grp["ratio"], 1.0)
                    self.assertEqual(s_grp["direction"], "missed_support_risk")

            self.assertNotIn("fairness_audit", org_embedded)

            # 5. D24 on-leave employees excluded from scored counts and denominators
            self.assertEqual(res1["safe_summary"]["quality_counts"]["on_leave_count"], 2)
            self.assertEqual(res1["safe_summary"]["key_counts"]["on_leave"], 2)
            self.assertEqual(res1["safe_summary"]["key_counts"]["active_employees"], 51)
            self.assertEqual(res1["safe_summary"]["key_counts"]["scored"], 51)
            self.assertEqual(sum(res1["safe_summary"]["key_counts"]["band_counts"].values()), 51)

            hr_html_text = Path(res1["build"]["paths"]["hr_html"]).read_text(encoding="utf-8")
            hr_payload_text = Path(res1["build"]["paths"]["hr_payload"]).read_text(encoding="utf-8")
            summary_text = res1["summary_path"].read_text(encoding="utf-8")
            for leave_ident in ("SYN_LEAVE_01", "SYN_LEAVE_02", "가상휴직01", "가상휴직02"):
                self.assertNotIn(leave_ident, hr_html_text)
                self.assertNotIn(leave_ident, hr_payload_text)
                self.assertNotIn(leave_ident, summary_text)
                self.assertNotIn(leave_ident, org_html_text)

            # 6. D31 --exclude-ids removes objecting employee from ALL outputs & records integer count only in audit.jsonl
            self.assertEqual(res1["safe_summary"]["excluded_objector_count"], 1)
            self.assertEqual(res1["safe_summary"]["quality_counts"]["total_employees"], 53)
            for obj_ident in ("SYN_OBJ_01", "가상거부01"):
                self.assertNotIn(obj_ident, summary_text)
                self.assertNotIn(obj_ident, org_html_text)
                self.assertNotIn(obj_ident, hr_payload_text)
                self.assertNotIn(obj_ident, hr_html_text)

            audit_entries = verify_audit_log(res1["state_dir"])
            self.assertGreaterEqual(len(audit_entries), 3)
            for entry in audit_entries:
                self.assertEqual(entry["excluded_objector_count"], 1)
            audit_raw = (res1["state_dir"] / "audit.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("SYN_OBJ_01", audit_raw)
            self.assertNotIn("가상거부01", audit_raw)

            # 7. Protected-attribute invariance: mutating sex, age, birth_date, nationality, marital_status,
            #    residence_district, and sick_days yields identical scores, bands, and probabilities!
            mutated_xlsx = tmp_dir / "invariants_mutated.xlsx"
            _mutate_protected_attributes_xlsx(xlsx_path, mutated_xlsx)

            res_mut = _run_full_cli_pipeline(
                mutated_xlsx,
                work_dir=tmp_dir / "run_mut",
                as_of="2026-04-30",
                exclude_ids_path=ex_file,
                hr_file=True,
                purpose="보호속성 불변성 검증",
                strict_suppress=True,
            )
            hr_payload_mut = json.loads(Path(res_mut["build"]["paths"]["hr_payload"]).read_text(encoding="utf-8"))
            self.assertEqual(hr_payload_1["employees"], hr_payload_mut["employees"])
            self.assertEqual(res1["safe_summary"]["key_counts"], res_mut["safe_summary"]["key_counts"])
            self.assertEqual(
                canonical_sha256(res1["safe_summary"]["suppressed_slices"]),
                canonical_sha256(res_mut["safe_summary"]["suppressed_slices"]),
            )
            self.assertEqual(
                canonical_sha256(res1["safe_summary"]["driver_themes"]),
                canonical_sha256(res_mut["safe_summary"]["driver_themes"]),
            )

            # Direct engine score_production_cohort check for exact float equality on score & prob
            as_of_date = datetime.date(2026, 4, 30)
            aliases_path = CONFIG_DIR / "aliases.json"
            fixture_map_path = CONFIG_DIR / "mapping-fixture.json"
            ex_set = read_exclude_ids_file(ex_file)
            gate = load_and_verify_model_gate(
                CONFIG_DIR / "model" / "scorecard-v1-frozen.json",
                HOLDOUT_RESULT_PATH,
                dev_mode=False,
                survey_identified=False,
            )

            def _score_wb(wb_file: Path, *, check_uncut_assert: bool = False) -> dict[str, tuple[float, str, float]]:
                insp = inspect_workbook(wb_file)
                mres = resolve_mapping(insp, aliases_path=aliases_path, fixture_mapping_path=fixture_map_path)
                wb_d = read_workbook(wb_file)
                loaded = load_tables(wb_d, mres, exclude_ids=ex_set, include_labels=False, survey_identified=False)
                if check_uncut_assert:
                    with self.assertRaises(AsOfAssertionError):
                        assert_as_of_cut(loaded.tables, as_of_date)
                cut_r = apply_as_of_cut(loaded, as_of_date)
                assert_as_of_cut(cut_r.tables, as_of_date)
                q_r = run_quality_audit(cut_r, loaded_raw_tables=loaded.tables)
                f_r = compute_features(q_r.active_tables, as_of_date, survey_identified=False)
                s_r = score_production_cohort(
                    f_r,
                    gate,
                    annual_rate=0.15,
                    identifiers_by_id=loaded.identifiers_by_id,
                    active_tables=q_r.active_tables,
                )
                return {
                    rec["employee_id"]: (rec["score"], rec["band"], rec["prob"])
                    for rec in s_r.employee_records
                }

            base_scores = _score_wb(xlsx_path, check_uncut_assert=True)
            mut_scores = _score_wb(mutated_xlsx)
            self.assertEqual(set(base_scores.keys()), set(mut_scores.keys()))
            for eid in base_scores:
                b_sc, b_bd, b_pr = base_scores[eid]
                m_sc, m_bd, m_pr = mut_scores[eid]
                self.assertAlmostEqual(b_sc, m_sc, places=12, msg=f"Score changed for {eid}")
                self.assertEqual(b_bd, m_bd, msg=f"Band changed for {eid}")
                self.assertAlmostEqual(b_pr, m_pr, places=12, msg=f"Prob changed for {eid}")

    def test_fallback_mode_e2e_acceptance6(self) -> None:
        xlsx_path = FIXTURES_DIR / "invariants_base.xlsx"
        self.assertTrue(xlsx_path.is_file(), f"Missing fixture: {xlsx_path}")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            holdout_data = json.loads(HOLDOUT_RESULT_PATH.read_text(encoding="utf-8"))
            failed_holdout = {
                **holdout_data,
                "status": "failed",
                "halt_release": False,
            }
            failed_path = tmp_dir / "holdout-failed.json"
            failed_path.write_text(json.dumps(failed_holdout), encoding="utf-8")

            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=tmp_dir / "fb_run",
                as_of="2026-04-30",
                hr_file=True,
                purpose="test",
                holdout_result_path=failed_path,
                strict_suppress=True,
            )

            build_out = res["build"]
            self.assertTrue(build_out["fallback_mode"])
            self.assertEqual(build_out["mode"], "fallback")
            self.assertFalse(build_out["hr_file_generated"])
            self.assertIsNotNone(build_out["hr_file_skipped_reason"])
            self.assertIsNone(build_out["paths"]["hr_html"])
            self.assertIsNone(build_out["paths"]["hr_payload"])
            self.assertFalse((res["out_dir"] / "hr-local-dashboard.html").exists())
            self.assertFalse((res["out_dir"] / "hr-payload.canonical.json").exists())

            summary = res["safe_summary"]
            self.assertEqual(summary["mode"], "fallback")
            self.assertEqual(summary["key_counts"]["scored"], 0)
            self.assertNotIn("band_counts", summary["key_counts"])
            self.assertNotIn("band_shares", summary["key_counts"])
            self.assertIsNone(summary["driver_themes"])
            self.assertIsNone(summary["fairness_audit"])
            self.assertIsNotNone(summary["fallback_metrics"])
            for mkey in (
                "overtime_change_pct",
                "leave_use_ratio",
                "pay_band_position",
                "pay_band_position_distribution",
                "survey_means",
            ):
                self.assertIn(mkey, summary["fallback_metrics"])

            for mkey in ("overtime_change_pct", "leave_use_ratio", "pay_band_position", "survey_means"):
                mblock = summary["fallback_metrics"][mkey]
                mdivs = {d["key"]: d for d in mblock["division"]}
                self.assertTrue(mdivs["DivSmall"]["suppressed"])
                self.assertTrue(mdivs["DivComp"]["suppressed"])
                self.assertFalse(mdivs["DivAlpha"]["suppressed"])
                mteams = {(t["division_name"], t["org_unit_name"]): t for t in mblock["org_unit"]}
                self.assertTrue(mteams[("DivSmall", "SmallTeam")]["suppressed"])
                self.assertTrue(mteams[("DivAlpha", "AlphaSmall")]["suppressed"])
                self.assertTrue(mteams[("DivAlpha", "AlphaMid")]["suppressed"])
                self.assertFalse(mteams[("DivAlpha", "AlphaLarge")]["suppressed"])

            org_html = res["org_html_path"].read_text(encoding="utf-8")
            self.assertIn("모델 미사용", org_html)
            self.assertNotIn("Spiegelhalter", org_html)
            self.assertNotIn("대체비용 시나리오", org_html)
            self.assertNotIn("expected_exits", org_html)
            self.assertNotIn('id="funnel-plot"', org_html)
            self.assertNotIn('id="replacement-cost"', org_html)

            _, embedded = _extract_embedded_json_raw_and_parsed(org_html)
            self.assertEqual(embedded["mode"], "fallback")
            self.assertIsNone(embedded.get("funnel_plot"))
            self.assertIsNone(embedded.get("replacement_cost"))
            self.assertIsNone(embedded.get("driver_themes"))

            self.assertEqual(res["audit_html"]["status"], "ok")
            self.assertTrue(res["audit_html"]["passed"])

            audit_entries = verify_audit_log(res["state_dir"])
            actions = [e["action"] for e in audit_entries]
            self.assertIn("build", actions)
            self.assertIn("render-org", actions)
            self.assertNotIn("hr-file", actions)

    def test_d33_d34_default_hr_internal_visibility_and_name_masking_e2e(self) -> None:
        xlsx_path = FIXTURES_DIR / "invariants_base.xlsx"
        self.assertTrue(xlsx_path.is_file())
        with tempfile.TemporaryDirectory() as tmp:
            res = _run_full_cli_pipeline(
                xlsx_path,
                work_dir=Path(tmp),
                as_of="2026-04-30",
                hr_file=True,
                purpose="HR 내부 전체 노출 및 이름 마스킹 검증",
                strict_suppress=False,
            )
            self.assertEqual(res["audit_html"]["status"], "ok")
            self.assertTrue(res["audit_html"]["passed"])
            # D33: DivSmall (<5) and SmallTeam are NOT suppressed in default HR mode
            slices_1d = res["safe_summary"]["suppressed_slices"]["slices_1d"]
            div_map = {d["key"]: d for d in slices_1d["division"]}
            self.assertFalse(div_map["DivSmall"]["suppressed"])
            self.assertIsNotNone(div_map["DivSmall"]["count"])
            self.assertIsNotNone(div_map["DivSmall"]["band_counts"]["High"])
            # D33: Fairness nationality (<5 subgroup) is exposed with small_sample_caution=True
            nat = res["safe_summary"]["fairness_audit"]["attributes"]["nationality"]
            self.assertFalse(nat["suppressed"])
            self.assertTrue(any(g["small_sample_caution"] for g in nat["groups"].values()))
            # D34: Every employee name in HR-local HTML & payload is masked (contains '*', zero raw names)
            hr_payload = json.loads(Path(res["build"]["paths"]["hr_payload"]).read_text(encoding="utf-8"))
            hr_html = Path(res["build"]["paths"]["hr_html"]).read_text(encoding="utf-8")
            self.assertTrue(hr_payload["employees"])
            for emp in hr_payload["employees"]:
                self.assertIn("*", emp["name"])
                self.assertEqual(emp["name"], emp["masked_name"])
            wb = read_workbook(xlsx_path)
            emp_sheet = wb.sheets.get("v_employees_current") or wb.sheets.get("employees_current")
            name_col = emp_sheet.headers.index("name")
            for row in emp_sheet.rows:
                raw_n = str(row[name_col] or "").strip()
                if len(raw_n) >= 2:
                    self.assertNotIn(raw_n, hr_html)

    def test_generate_fixtures_deterministic_and_clean(self) -> None:
        self.assertTrue(GENERATE_SCRIPT.is_file(), f"Missing generator: {GENERATE_SCRIPT}")
        expected_names = (
            "prompt_injection.xlsx",
            "xss_payload.xlsx",
            "formula_injection.xlsx",
            "hidden_and_comments.xlsx",
            "invariants_base.xlsx",
        )
        with tempfile.TemporaryDirectory() as tmp:
            dir_a = Path(tmp) / "a"
            dir_b = Path(tmp) / "b"
            for d in (dir_a, dir_b):
                proc = subprocess.run(
                    [sys.executable, "-I", str(GENERATE_SCRIPT), "--out-dir", str(d)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)

            for fname in expected_names:
                committed = FIXTURES_DIR / fname
                self.assertTrue(committed.is_file(), f"Missing committed fixture: {committed}")
                bytes_a = (dir_a / fname).read_bytes()
                bytes_b = (dir_b / fname).read_bytes()
                self.assertEqual(
                    hashlib.sha256(bytes_a).hexdigest(),
                    hashlib.sha256(bytes_b).hexdigest(),
                    msg=f"Generator non-deterministic for {fname}",
                )
                self.assertEqual(
                    hashlib.sha256(committed.read_bytes()).hexdigest(),
                    hashlib.sha256(bytes_a).hexdigest(),
                    msg=f"Committed {fname} out of sync with generate_fixtures.py",
                )


if __name__ == "__main__":
    unittest.main()
