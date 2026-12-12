"""Tests for compare.py (layer 1, skill-ab D-04).

Run from tools/skill-ab: python3 -B -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

import compare  # noqa: E402


def write_xlsx(path: Path, sheets: dict[str, list[list[str]]]) -> None:
    """A minimal workbook with inline-string cells."""
    path.parent.mkdir(parents=True, exist_ok=True)
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    with zipfile.ZipFile(path, "w") as z:
        entries, rels = [], []
        for i, (name, rows) in enumerate(sheets.items(), start=1):
            entries.append(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>')
            rels.append(f'<Relationship Id="rId{i}" Target="worksheets/sheet{i}.xml" Type="x"/>')
            body = "".join(
                f'<row r="{r}">'
                + "".join(
                    f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{escape(v)}</t></is></c>' for c, v in enumerate(row)
                )
                + "</row>"
                for r, row in enumerate(rows, start=1)
            )
            z.writestr(f"xl/worksheets/sheet{i}.xml", f'<worksheet xmlns="{main}"><sheetData>{body}</sheetData></worksheet>')
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel_ns}"><sheets>{"".join(entries)}</sheets></workbook>')
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(rels)}</Relationships>',
        )


class MaskTest(unittest.TestCase):
    def test_pseudonyms_and_version_tags_are_masked(self) -> None:
        self.assertEqual(compare.mask("P-004, P-117 in run_v0.3.12-r2"), "P-*, P-* in run_v*")
        self.assertEqual(compare.mask("analysis_2026-04-30_v0.3.13.json"), "analysis_2026-04-30_v*.json")
        self.assertEqual(compare.mask("TOP-1 and P-12a stay"), "TOP-1 and P-12a stay")


class CompareTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_root(self, name: str, version: str, files: dict[str, object]) -> Path:
        out = self.root / name
        result = out / f"2026-04-30_v{version}" / "result"
        result.mkdir(parents=True)
        for file, content in files.items():
            target = result / file.replace("{v}", version)
            if file.endswith(".xlsx"):
                write_xlsx(target, content)
            elif file.endswith(".json"):
                target.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
            else:
                target.write_text(content, encoding="utf-8")
        return out

    def test_same_content_with_other_pseudonyms_and_versions_is_equal(self) -> None:
        a = self.run_root("a", "0.3.12", {
            "analysis_v{v}.json": {"top": [{"pseudonym": "P-001", "score": 3}], "files": ["x_v0.3.12.xlsx"]},
            "risk_v{v}.xlsx": {"직원": [["가명ID", "점수"], ["P-001", "3"]], "백테스트": [["하 등급 퇴사자", "P-004, P-009"]]},
            "dash_v{v}.html": "<td>P-001</td><p>source x_v0.3.12.xlsx</p>",
        })  # fmt: skip
        b = self.run_root("b", "0.3.13", {
            "analysis_v{v}.json": {"top": [{"pseudonym": "P-077", "score": 3}], "files": ["x_v0.3.13.xlsx"]},
            "risk_v{v}.xlsx": {"직원": [["가명ID", "점수"], ["P-077", "3"]], "백테스트": [["하 등급 퇴사자", "P-110, P-002"]]},
            "dash_v{v}.html": "<td>P-077</td><p>source x_v0.3.13.xlsx</p>",
        })  # fmt: skip
        self.assertEqual(compare.compare_outputs(a, b), [])

    def test_differences_are_reported_by_place_not_value(self) -> None:
        a = self.run_root("a", "0.0.1", {"analysis_v{v}.json": {"grades": {"상": 1}}, "risk_v{v}.xlsx": {"s": [["h"], ["1"]]}})
        b = self.run_root("b", "0.0.1", {"analysis_v{v}.json": {"grades": {"상": 2}}, "risk_v{v}.xlsx": {"s": [["h"], ["2"], ["3"]]}})
        lines = [d.line() for d in compare.compare_outputs(a, b)]
        self.assertIn("2026-04-30_v*/result/analysis_v*.json | $.grades.상 | 1", lines)
        self.assertIn("2026-04-30_v*/result/risk_v*.xlsx | sheet s: rows | 2", lines)
        self.assertFalse(any("2" == part.strip() for line in lines for part in line.split("|")[1:2]))

    def test_a_file_on_one_side_only_is_a_difference(self) -> None:
        a = self.run_root("a", "0.0.1", {"analysis_v{v}.json": {}, "extra_v{v}.md": "x"})
        b = self.run_root("b", "0.0.1", {"analysis_v{v}.json": {}})
        self.assertEqual([d.place for d in compare.compare_outputs(a, b)], ["file on one side only"])

    def test_private_files_are_never_read(self) -> None:
        a = self.run_root("a", "0.0.1", {"analysis_v{v}.json": {}})
        b = self.run_root("b", "0.0.1", {"analysis_v{v}.json": {}})
        for root in (a, b):
            private = root / "2026-04-30_v0.0.1" / "private"
            private.mkdir()
            (private / "id_map.csv").write_text("MARKER-NAME", encoding="utf-8")
        self.assertEqual(compare.compare_outputs(a, b), [])
        self.assertNotIn("private", " ".join(compare.result_files(a)))
        with self.assertRaises(compare.CompareError):
            compare._guard(a / "x" / "private" / "id_map.csv", a)
        # A base folder under /private (macOS temp) is not a private segment.
        self.assertEqual(compare._guard(Path("/private/tmp/r/x.json"), Path("/private/tmp/r")), Path("/private/tmp/r/x.json"))

    def test_xlsx_reader_keeps_sheet_order_and_cells(self) -> None:
        path = self.root / "w.xlsx"
        write_xlsx(path, {"둘": [["a", "b"]], "하나": [["c"]]})
        self.assertEqual(compare.read_xlsx(path), {"둘": [["a", "b"]], "하나": [["c"]]})


class Layer1Test(unittest.TestCase):
    """Steps are small Python commands, so no plugin is needed."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def arm(self, name: str, body: str) -> Path:
        plugin = self.root / name
        plugin.mkdir()
        (plugin / "make.py").write_text(
            "import json, random, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[1]) / '2026-04-30_v1' / 'result'\nout.mkdir(parents=True)\n" + body,
            encoding="utf-8",
        )
        return plugin

    def target(self) -> dict:
        return {"steps": [[sys.executable, "-B", "{plugin}/make.py", "{out}"]]}

    def test_deterministic_arms_pass_a_a_and_get_compared(self) -> None:
        a = self.arm("a", "(out / 'r.json').write_text(json.dumps({'n': 1}))\n")
        b = self.arm("b", "(out / 'r.json').write_text(json.dumps({'n': 2}))\n")
        result = compare.layer1(self.target(), {"xa": a, "xb": b}, "xa", "xb", self.root / "l1")
        self.assertTrue(result.aa_passed)
        self.assertEqual([d.place for d in result.ab], ["$.n"])

    def test_an_arm_that_differs_from_itself_stops_the_comparison(self) -> None:
        a = self.arm("a", "(out / 'r.json').write_text(json.dumps({'n': random.random()}))\n")
        b = self.arm("b", "(out / 'r.json').write_text(json.dumps({'n': 2}))\n")
        result = compare.layer1(self.target(), {"xa": a, "xb": b}, "xa", "xb", self.root / "l1")
        self.assertFalse(result.aa_passed)
        self.assertIsNone(result.ab)

    def test_private_folders_are_removed_after_the_steps(self) -> None:
        a = self.arm("a", "(out / 'r.json').write_text('{}')\n(out.parent / 'private').mkdir()\n"
                          "(out.parent / 'private' / 'id_map.csv').write_text('x')\n")
        compare.run_steps(self.target(), a, self.root / "out")
        self.assertEqual(list((self.root / "out").glob("*/private")), [])
        self.assertTrue((self.root / "out" / "2026-04-30_v1" / "result" / "r.json").is_file())

    def test_a_failing_step_is_reported_with_its_exit_code(self) -> None:
        a = self.arm("a", "sys.exit(3)\n")
        with self.assertRaisesRegex(compare.CompareError, "exited 3"):
            compare.run_steps(self.target(), a, self.root / "out")


if __name__ == "__main__":
    unittest.main()
