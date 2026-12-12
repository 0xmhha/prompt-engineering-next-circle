"""Tests for preprocess.py (plan step 2). Run from the plugin folder:

    python3 -B -m unittest discover -s tests
"""

import contextlib
import copy
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "skills" / "find-attrition-signals" / "scripts"))

import preprocess  # noqa: E402
import xlsx_read  # noqa: E402

FIXTURE = PLUGIN / "evals" / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
MAPPING = json.loads((PLUGIN / "tests" / "fixture_mapping.json").read_text(encoding="utf-8"))


def run_main(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = preprocess.main(argv)
    return code, out.getvalue(), err.getvalue()


def rename_header(src, dst, old, new):
    """Copy a workbook, renaming a header cell (inline or shared string) that occurs once in the workbook."""
    found = 0
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith(".xml") and item.filename.startswith("xl/"):
                text = data.decode("utf-8")
                found += text.count(f"<t>{old}</t>")
                data = text.replace(f"<t>{old}</t>", f"<t>{new}</t>").encode("utf-8")
            zout.writestr(item, data)
    assert found == 1, f"header {old!r} found {found} times"


class PreprocessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hr-signal-test-"))
        cls.book = xlsx_read.load(FIXTURE)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def write_mapping(self, mapping, name):
        p = self.tmp / name
        p.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")
        return p

    def apply(self, out_name, mapping=None, workbook=FIXTURE):
        m = self.write_mapping(mapping or MAPPING, out_name + ".json")
        return run_main(["apply", "--input", str(workbook), "--mapping", str(m), "--out", str(self.tmp / out_name)])

    def test_two_runs_give_identical_files(self):
        self.assertEqual(self.apply("run1")[0], 0)
        self.assertEqual(self.apply("run2")[0], 0)
        a, b = self.tmp / "run1" / "2026-04-30", self.tmp / "run2" / "2026-04-30"
        files = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
        self.assertIn(Path("tables/overtime.csv"), files)
        for f in files:
            self.assertEqual((a / f).read_bytes(), (b / f).read_bytes(), f"{f} differs between runs")

    def test_fixture_counts(self):
        code, out, _ = self.apply("counts")
        self.assertEqual(code, 0)
        man = json.loads((self.tmp / "counts" / "2026-04-30" / "tables" / "manifest.json").read_text())
        self.assertEqual(man["people"], 186)
        self.assertEqual(man["rows_cut_after_reference_date"]["overtime"], 532)
        self.assertEqual(man["rows_cut_after_reference_date"]["reviews"], 161)
        self.assertTrue(man["grades_possible"])
        self.assertEqual(man["unmapped"], [])

    def test_no_identifier_in_any_output_or_printed_line(self):
        code, out, err = self.apply("ids")
        self.assertEqual(code, 0)
        names = {r["name"] for r in self.book["v_employees_current"]} | {r["name"] for r in self.book["hr_employees"]}
        ids = {preprocess.norm_key(r["employee_id"]) for r in self.book["v_employees_current"]}
        _, schema_out, _ = run_main(["schema", "--input", str(FIXTURE)])
        run = self.tmp / "ids" / "2026-04-30"
        texts = {"schema": schema_out, "apply stdout": out + err}
        texts.update({str(p): p.read_text(encoding="utf-8") for p in (run / "tables").iterdir()})
        for where, text in texts.items():
            for n in names:
                self.assertNotIn(n, text, f"a name appears in {where}")
            tokens = set(re.findall(r"[\w.]+", text))
            self.assertFalse(ids & tokens, f"an employee number appears in {where}")
        id_map = (run / "private" / "id_map.csv").read_text(encoding="utf-8")
        self.assertIn(sorted(ids)[0], id_map)
        self.assertEqual((run / "private" / "id_map.csv").stat().st_mode & 0o777, 0o600)

    def test_schema_withholds_protected_values(self):
        _, out, _ = run_main(["schema", "--input", str(FIXTURE)])
        self.assertIn("- sex: protected, values withheld", out)
        self.assertIn("- name: identifier, values withheld", out)
        self.assertIn("- contract_end_date: date (Excel serial)", out)
        survey = out[out.index("## hr_survey_answers"):].split("\n\n")[0].splitlines()[1:]
        self.assertTrue(survey)
        for line in survey:
            self.assertTrue(line.endswith(": protected, values withheld"), line)

    def test_renamed_column_is_handled_through_the_mapping(self):
        variant = self.tmp / "renamed.xlsx"
        rename_header(FIXTURE, variant, "overtime_hours", "ot_hrs")
        m = copy.deepcopy(MAPPING)
        m["tables"]["overtime"]["fields"]["overtime_hours"] = "ot_hrs"
        code, _, err = self.apply("renamed", m, variant)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.apply("orig", None)[0], 0)
        def values(name):
            rows = (self.tmp / name / "2026-04-30" / "tables" / "overtime.csv").read_text().splitlines()[1:]
            return sorted(r.split(",", 1)[1] for r in rows)
        self.assertEqual(values("renamed"), values("orig"))

    def test_missing_scoring_column_is_recorded(self):
        m = copy.deepcopy(MAPPING)
        m["tables"]["overtime"]["fields"]["overtime_hours"] = None
        code, out, _ = self.apply("missing", m)
        self.assertEqual(code, 0)
        man = json.loads((self.tmp / "missing" / "2026-04-30" / "tables" / "manifest.json").read_text())
        self.assertFalse(man["grades_possible"])
        self.assertIn({"field": "overtime.overtime_hours", "role": "scoring"}, man["unmapped"])
        self.assertIn("no grades", out)

    def test_missing_optional_table_is_recorded(self):
        m = copy.deepcopy(MAPPING)
        del m["tables"]["exits"]
        code, _, _ = self.apply("noexits", m)
        self.assertEqual(code, 0)
        man = json.loads((self.tmp / "noexits" / "2026-04-30" / "tables" / "manifest.json").read_text())
        self.assertTrue(man["grades_possible"])
        self.assertIn({"field": "exits.*", "role": "optional"}, man["unmapped"])
        self.assertFalse((self.tmp / "noexits" / "2026-04-30" / "tables" / "exits.csv").exists())

    def test_mapping_to_a_missing_column_is_refused(self):
        m = copy.deepcopy(MAPPING)
        m["tables"]["pay"]["fields"]["base"] = "no_such_column"
        code, _, err = self.apply("badcol", m)
        self.assertEqual(code, 2)
        self.assertIn("no_such_column", err)

    def test_identifier_or_protected_column_cannot_feed_a_field(self):
        for col in ("name", "age"):
            m = copy.deepcopy(MAPPING)
            m["tables"]["people"]["fields"]["division"] = col
            code, _, err = self.apply("leak-" + col, m)
            self.assertEqual(code, 2, col)
            self.assertIn(col, err)

    def test_output_inside_the_plugin_is_refused(self):
        m = self.write_mapping(MAPPING, "inside.json")
        code, _, err = run_main(["apply", "--input", str(FIXTURE), "--mapping", str(m), "--out", str(PLUGIN / "out")])
        self.assertEqual(code, 2)
        self.assertIn("inside the plugin", err)
        self.assertFalse((PLUGIN / "out").exists())

    def test_existing_run_needs_overwrite(self):
        self.assertEqual(self.apply("again")[0], 0)
        code, _, err = self.apply("again")
        self.assertEqual(code, 2)
        self.assertIn("--overwrite", err)

    def test_people_hired_after_the_reference_date_are_left_out(self):
        book = {
            "people": [
                {"id": "1", "div": "D", "team": "T", "hired": "2020-01-01", "asof": "2026-04-30"},
                {"id": "2", "div": "D", "team": "T", "hired": "2026-05-02", "asof": "2026-04-30"},
            ],
            "ot": [
                {"id": "1", "m": "2026-04", "h": "3"},
                {"id": "2", "m": "2026-04", "h": "5"},
                {"id": "1", "m": "2026-05", "h": "4"},
            ],
        }
        preprocess.IDENTIFIER_COLUMNS.add("id")
        try:
            mapping = {"reference_date": "2026-04-30", "tables": {
                "people": {"sheet": "people", "fields": {"key": "id", "division": "div", "team": "team", "hire_date": "hired"}},
                "overtime": {"sheet": "ot", "fields": {"key": "id", "month": "m", "overtime_hours": "h"}}}}
            ref, tables, id_map, man = preprocess.build(book, b"workbook", mapping)
        finally:
            preprocess.IDENTIFIER_COLUMNS.discard("id")
        self.assertEqual(man["people"], 1)
        self.assertEqual(man["people_hired_after_reference_date"], 1)
        self.assertEqual(len(tables["overtime"][1]), 1)  # person 2 dropped, May cut
        self.assertEqual(man["rows_cut_after_reference_date"]["overtime"], 1)
        self.assertEqual(man["rows_without_a_person"]["overtime"], 1)

    def test_pseudonyms_follow_the_workbook(self):
        keys = [str(i) for i in range(1, 51)]
        a = preprocess.pseudonyms(b"month A", keys)
        self.assertEqual(a, preprocess.pseudonyms(b"month A", keys))
        b = preprocess.pseudonyms(b"month B", keys)
        self.assertNotEqual(a, b)
        self.assertNotEqual([a[k] for k in keys], [f"P-{i:03d}" for i in range(1, 51)])


if __name__ == "__main__":
    unittest.main()
