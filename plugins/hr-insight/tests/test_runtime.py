"""TDD tests for runtime guards, stdlib-only imports, isolation, and vendor verification."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
RUN_PY = ENGINE_DIR / "run.py"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


def _minimal_xlsx_bytes() -> bytes:
    """Create a tiny valid .xlsx archive in memory for CLI tests."""
    import zipfile

    buf = io.BytesIO()
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<workbookPr date1904="0"/>'
        "<sheets>"
        '<sheet name="v_employees_current" sheetId="1" r:id="rId1"/>'
        "</sheets>"
        "</workbook>"
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        "</Relationships>"
    )
    sheet1 = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1">'
        '<c r="A1" t="inlineStr"><is><t>employee_id</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>name</t></is></c>'
        "</row>"
        '<row r="2">'
        '<c r="A2" t="inlineStr"><is><t>SECRET_EMP_001</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>SECRET_PERSON_NAME</t></is></c>'
        "</row>"
        "</sheetData>"
        "</worksheet>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1)
    return buf.getvalue()


class TestRuntimeAndPackaging(unittest.TestCase):
    """Verify stdlib-only imports, self-containment, Python guard, and vendor check."""

    def test_stdlib_only_imports_in_engine(self) -> None:
        self.assertTrue(RUN_PY.exists(), f"Missing {RUN_PY}")
        allowed_local = {"hr_insight", "pii_masker"}
        stdlib = sys.stdlib_module_names
        violations: list[str] = []

        for py_file in sorted(ENGINE_DIR.rglob("*.py")):
            if "__pycache__" in py_file.parts:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        if top not in stdlib and top not in allowed_local:
                            violations.append(f"{py_file}: import {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    if node.module:
                        top = node.module.split(".")[0]
                        if top not in stdlib and top not in allowed_local:
                            violations.append(f"{py_file}: from {node.module} import ...")

        self.assertEqual(violations, [], f"Non-stdlib imports found: {violations}")

    def test_no_parent_dot_dot_slash_inside_plugin(self) -> None:
        forbidden = ".." + "/"
        offenders: list[str] = []
        for path in sorted(PLUGIN_ROOT.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if forbidden in content:
                offenders.append(str(path.relative_to(PLUGIN_ROOT)))
        self.assertEqual(offenders, [], f"Found parent path reference in: {offenders}")

    def test_python_version_guard_helper_returns_3_for_old_python(self) -> None:
        import run

        buf = io.StringIO()
        with redirect_stderr(buf):
            code = run.check_python_version((3, 9, 6, "final", 0))
        self.assertEqual(code, 3)
        msg = buf.getvalue()
        self.assertIn("3.11", msg)
        self.assertIn("python.org", msg)
        self.assertIn("brew", msg.lower())

        buf_ok = io.StringIO()
        with redirect_stderr(buf_ok):
            code_ok = run.check_python_version((3, 11, 0, "final", 0))
        self.assertEqual(code_ok, 0)
        self.assertEqual(buf_ok.getvalue(), "")

    def test_python_version_guard_runs_before_non_sys_imports_in_subprocess(self) -> None:
        script = (
            "import sys, runpy; "
            "sys.version_info = (3, 10, 12, 'final', 0); "
            f"runpy.run_path({str(RUN_PY)!r}, run_name='__main__')"
        )
        proc = subprocess.run(
            [sys.executable, "-I", "-c", script],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 3, msg=proc.stdout + proc.stderr)
        self.assertIn("python.org", proc.stderr)
        self.assertIn("Homebrew", proc.stderr)

    def test_version_guard_executes_before_importing_other_modules(self) -> None:
        tree = ast.parse(RUN_PY.read_text(encoding="utf-8"))
        seen_guard = False
        imports_before_guard: list[str] = []
        for stmt in tree.body:
            if isinstance(stmt, ast.Import):
                names = [a.name for a in stmt.names]
                if not seen_guard and names != ["sys"]:
                    imports_before_guard.extend(names)
            elif isinstance(stmt, ast.ImportFrom):
                if stmt.module != "__future__" and not seen_guard:
                    imports_before_guard.append(stmt.module or "")
            elif isinstance(stmt, ast.If):
                src = ast.get_source_segment(RUN_PY.read_text(encoding="utf-8"), stmt) or ""
                if "check_python_version" in src:
                    seen_guard = True
        self.assertTrue(seen_guard, "Module-level check_python_version guard not found")
        self.assertEqual(
            imports_before_guard,
            [],
            f"Non-sys imports appeared before version check: {imports_before_guard}",
        )

    def test_isolated_mode_ignores_malicious_cwd_modules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            (tmp_dir / "json.py").write_text("raise RuntimeError('malicious json')\n", encoding="utf-8")
            (tmp_dir / "xlsx.py").write_text("raise RuntimeError('malicious xlsx')\n", encoding="utf-8")
            xlsx_path = tmp_dir / "sample.xlsx"
            xlsx_path.write_bytes(_minimal_xlsx_bytes())

            env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PYTHONPATH": str(tmp_dir)}
            proc = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "inspect", str(xlsx_path)],
                cwd=str(tmp_dir),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr + proc.stdout)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "ok")
            self.assertNotIn("SECRET_EMP_001", proc.stdout)
            self.assertNotIn("SECRET_PERSON_NAME", proc.stdout)

    def test_verify_vendor_passes_and_detects_tamper_missing_and_extra(self) -> None:
        import run

        with tempfile.TemporaryDirectory() as tmp:
            vendor_dir = Path(tmp) / "vendor"
            pkg_dir = vendor_dir / "pii_masker"
            pkg_dir.mkdir(parents=True)
            init_file = pkg_dir / "__init__.py"
            classes_file = pkg_dir / "classes.py"
            init_file.write_text('"""init"""\n', encoding="utf-8")
            classes_file.write_text('CLASSES = ("feature",)\n', encoding="utf-8")

            manifest = vendor_dir / "VENDOR.sha256"
            lines = []
            for f in (init_file, classes_file):
                digest = hashlib.sha256(f.read_bytes()).hexdigest()
                lines.append(f"{digest}  pii_masker/{f.name}")
            manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")

            # Add __pycache__ artifact — must be ignored by verifier
            pycache = pkg_dir / "__pycache__"
            pycache.mkdir()
            (pycache / "classes.cpython-312.pyc").write_bytes(b"bytecode")

            # Valid vendor passes
            res = run.verify_vendor(vendor_dir)
            self.assertTrue(res["ok"], res)
            proc = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "verify-vendor", "--vendor-dir", str(vendor_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["status"], "ok")

            # Tamper byte -> fails with exit 4
            classes_file.write_text('CLASSES = ("tampered",)\n', encoding="utf-8")
            proc_tamper = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "verify-vendor", "--vendor-dir", str(vendor_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_tamper.returncode, 4)
            tamper_json = json.loads(proc_tamper.stdout)
            self.assertEqual(tamper_json["status"], "error")
            self.assertTrue(tamper_json["mismatched"])

            # Restore and add extra file -> fails with exit 4
            classes_file.write_text('CLASSES = ("feature",)\n', encoding="utf-8")
            extra = pkg_dir / "backdoor.py"
            extra.write_text("x = 1\n", encoding="utf-8")
            proc_extra = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "verify-vendor", "--vendor-dir", str(vendor_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_extra.returncode, 4)
            self.assertTrue(json.loads(proc_extra.stdout)["extra"])

            # Remove extra, delete classes.py -> missing file fails with exit 4
            extra.unlink()
            classes_file.unlink()
            proc_missing = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "verify-vendor", "--vendor-dir", str(vendor_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_missing.returncode, 4)
            self.assertTrue(json.loads(proc_missing.stdout)["missing"])

            # Remove manifest -> fails with exit 4
            manifest.unlink()
            proc_no_manifest = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "verify-vendor", "--vendor-dir", str(vendor_dir)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_no_manifest.returncode, 4)

    def test_real_vendor_if_present(self) -> None:
        manifest = ENGINE_DIR / "vendor" / "VENDOR.sha256"
        if not manifest.exists():
            self.skipTest("vendor/VENDOR.sha256 not yet synced by parallel Step 1 task")
        proc = subprocess.run(
            [sys.executable, "-I", str(RUN_PY), "verify-vendor"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "ok")

    def test_cli_exit_codes_for_missing_corrupt_and_placeholder_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            missing = tmp_dir / "missing.xlsx"
            proc_missing = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "inspect", str(missing)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_missing.returncode, 2)
            self.assertEqual(json.loads(proc_missing.stdout)["status"], "error")

            corrupt = tmp_dir / "corrupt.xlsx"
            corrupt.write_bytes(b"not a zip archive")
            proc_corrupt = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), "inspect", str(corrupt)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_corrupt.returncode, 2)
            self.assertEqual(json.loads(proc_corrupt.stdout)["status"], "error")

        for subcmd in ("build", "render-org", "audit-html"):
            proc = subprocess.run(
                [sys.executable, "-I", str(RUN_PY), subcmd],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "error")


if __name__ == "__main__":
    unittest.main()
