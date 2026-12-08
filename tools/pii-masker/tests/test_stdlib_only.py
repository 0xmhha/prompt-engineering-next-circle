from __future__ import annotations

import ast
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest


TOOL_ROOT = Path(__file__).resolve().parents[1]
LOCAL_ALLOWED = {"pii_masker"}


def _imported_roots(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                roots.add(node.module.split(".")[0])
    return roots


class TestStdlibOnlyAndSync(unittest.TestCase):
    def test_all_python_files_use_stdlib_only(self) -> None:
        py_files = sorted(TOOL_ROOT.rglob("*.py"))
        self.assertTrue(py_files, "Expected Python files under tools/pii-masker")
        for py_file in py_files:
            if "__pycache__" in py_file.parts:
                continue
            roots = _imported_roots(py_file)
            disallowed = sorted(
                r for r in roots
                if r not in sys.stdlib_module_names and r not in LOCAL_ALLOWED
            )
            self.assertEqual(
                disallowed,
                [],
                f"{py_file} has non-stdlib imports: {disallowed}",
            )

    def test_no_parent_relative_paths_in_package(self) -> None:
        pkg_files = sorted((TOOL_ROOT / "pii_masker").rglob("*.py"))
        self.assertTrue(pkg_files)
        for py_file in pkg_files:
            content = py_file.read_text(encoding="utf-8")
            self.assertNotIn("../", content, f"{py_file} contains ../")

    def test_sync_and_verify_detects_drift_and_passes_on_clean_copy(self) -> None:
        sync_script = TOOL_ROOT / "scripts" / "sync_to_plugin.py"
        src_pkg = TOOL_ROOT / "pii_masker"
        with tempfile.TemporaryDirectory() as tmp:
            vendor_dir = Path(tmp) / "vendor"
            res_sync = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_sync.returncode, 0, res_sync.stderr)
            manifest = vendor_dir / "VENDOR.sha256"
            self.assertTrue(manifest.is_file())

            # Verify succeeds on clean sync
            res_verify = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                    "--verify",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_verify.returncode, 0, res_verify.stderr)

            # Verify checks format: "<sha256>  pii_masker/<file>"
            lines = manifest.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines)
            for line in lines:
                digest, rel = line.split("  ", maxsplit=1)
                self.assertEqual(len(digest), 64)
                expected = hashlib.sha256((vendor_dir / rel).read_bytes()).hexdigest()
                self.assertEqual(digest, expected)

            # Tampering a vendored byte fails --verify
            target_file = vendor_dir / "pii_masker" / "classes.py"
            orig_bytes = target_file.read_bytes()
            target_file.write_bytes(orig_bytes + b"\n# tampered\n")
            res_tamper = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                    "--verify",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_tamper.returncode, 0)

            # Restore file, add extra file -> fails --verify
            target_file.write_bytes(orig_bytes)
            extra = vendor_dir / "pii_masker" / "extra.py"
            extra.write_text("x = 1\n", encoding="utf-8")
            res_extra = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                    "--verify",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_extra.returncode, 0)
            extra.unlink()

            # Deleting a file fails --verify
            (vendor_dir / "pii_masker" / "classes.py").unlink()
            res_missing = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                    "--verify",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(res_missing.returncode, 0)

            # Re-sync cleans up and passes again
            shutil.rmtree(vendor_dir)
            subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                ],
                check=True,
                capture_output=True,
            )
            res_ok = subprocess.run(
                [
                    sys.executable,
                    str(sync_script),
                    "--source",
                    str(src_pkg),
                    "--vendor",
                    str(vendor_dir),
                    "--verify",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res_ok.returncode, 0, res_ok.stderr)


if __name__ == "__main__":
    unittest.main()
