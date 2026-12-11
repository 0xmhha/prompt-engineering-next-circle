"""Tests for the eval case scaffolds and fixtures/eval_inputs.py.

Run from the plugin folder: python3 -B -m unittest discover -s tests -v
(-B keeps unittest from writing __pycache__/ beside the plugin's modules.)
"""

import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "skills" / "analyze-hr-attrition-risk" / "scripts"))

from xlsx_io import read_workbook  # noqa: E402

FIXTURE = PLUGIN / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
CASES = sorted(p.parent for p in PLUGIN.glob("evals/*/*/place-files.sh"))
DROPPED = {"missing-reviews-sheet": {"hr_performance_reviews"}, "no-labels": {"퇴사라벨"}}


def input_files(case: Path) -> list[str]:
    """The files the case's prompt says the run starts with."""
    match = re.search(r"^Input files: (.+)$", (case / "prompt.md").read_text(encoding="utf-8"), re.MULTILINE)
    assert match, f"{case.name}: no 'Input files:' line"
    return [name.strip() for name in match.group(1).split(",")]


def pycache_dirs() -> list[Path]:
    return list(PLUGIN.rglob("__pycache__"))


class ScaffoldTest(unittest.TestCase):
    def test_every_case_is_found(self) -> None:
        self.assertEqual(len(CASES), 11)

    def test_each_scaffold_builds_exactly_the_listed_inputs(self) -> None:
        before = pycache_dirs()
        fixture = read_workbook(FIXTURE)
        for case in CASES:
            with self.subTest(case=case.name), tempfile.TemporaryDirectory() as tmp:
                done = subprocess.run(["bash", str(case / "place-files.sh")], cwd=tmp, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)
                listed = input_files(case)
                for name in listed:
                    self.assertTrue((Path(tmp) / name).is_file(), name)
                written = sorted(str(p.relative_to(tmp)) for p in Path(tmp).rglob("*") if p.is_file())
                self.assertEqual(written, sorted(listed))
                workbook = Path(tmp) / FIXTURE.name
                if workbook.is_file():
                    placed = read_workbook(workbook)
                    self.assertEqual(set(fixture) - set(placed), DROPPED.get(case.name, set()))
                    for name, sheet in placed.items():
                        self.assertEqual(sheet, fixture[name], name)
        self.assertEqual(pycache_dirs(), before)

    def test_private_folder_is_owner_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(
                [sys.executable, "-B", str(PLUGIN / "fixtures" / "eval_inputs.py"), "result", "--to", tmp], check=True
            )
            self.assertEqual((Path(tmp) / "2026-04-30" / "private").stat().st_mode & 0o777, 0o700)

    def test_unknown_sheet_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            done = subprocess.run(
                [sys.executable, "-B", str(PLUGIN / "fixtures" / "eval_inputs.py"), "workbook", "--to", tmp,
                 "--drop", "없는시트"],
                capture_output=True, text=True,
            )  # fmt: skip
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("없는시트", done.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
