"""Tests for verify.py (plan step 3). Run from the plugin folder:

    python3 -B -m unittest discover -s tests

The golden test preprocesses the synthetic fixture and checks the figures of docs/specs/hr-signal/02-design.md
section 8 (last column). The small cases build tables in code.
"""

import contextlib
import csv
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN / "skills" / "find-attrition-signals" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import preprocess  # noqa: E402
import verify  # noqa: E402

FIXTURE = PLUGIN / "evals" / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
MAPPING = PLUGIN / "tests" / "fixture_mapping.json"
INDICATORS = PLUGIN / "skills" / "find-attrition-signals" / "references" / "indicators.md"


def quiet(fn, *a):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn(*a)
    return code, out.getvalue(), err.getvalue()


def write_calc(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=verify.CALC_HEADER, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


class FixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="hr-signal-verify-"))
        code, _, err = quiet(preprocess.main, ["apply", "--input", str(FIXTURE), "--mapping", str(MAPPING),
                                               "--out", str(cls.tmp)])
        assert code == 0, err
        cls.run_dir = cls.tmp / "2026-04-30"
        cls.manifest, cls.tables = verify.load_run(cls.run_dir)
        cls.calc, cls.detail, cls.meta = verify.compute(cls.manifest, cls.tables)
        cls.summary = verify.summarize(cls.manifest, cls.tables, cls.calc, cls.detail, cls.meta)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_golden_figures(self):
        s, c = self.summary, self.summary["check"]
        self.assertEqual((s["in_scope"], s["not_in_scope"]), (177, 9))
        self.assertEqual(s["grades"], {"상": 10, "중": 88, "하": 79, "미정": 0})
        self.assertEqual(s["risk_grades"], {"상": 10, "중": 82, "하": 85, "미정": 0})
        self.assertEqual(s["lifted_by_talent"], 6)
        self.assertEqual(s["labels"], {"보상 점검 대상": 14, "근태 확인": 41, "both": 5})
        self.assertEqual((c["evaluated"], c["voluntary_leavers"]), (165, 44))
        self.assertEqual(c["lift"], 2.08)
        self.assertEqual((c["recall"], c["recall_pct"]), (33, 75.0))
        self.assertEqual((c["flagged_risk"], c["flagged_risk_pct"], c["flagged_all"]), (84, 50.9, 90))
        self.assertTrue(c["over_cap"])

    def test_matching_calc_passes_and_one_wrong_cell_is_named(self):
        write_calc(self.run_dir / "calc.csv", self.calc)
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir)])
        self.assertEqual(code, 0, out)
        self.assertTrue(json.loads((self.run_dir / "summary.json").read_text())["verified"])
        rows = [dict(r) for r in self.calc]
        target = next(r for r in rows if r["scope"] == "대상" and r["pay"] == "0")
        target["pay"] = "1"
        write_calc(self.run_dir / "calc.csv", rows)
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir)])
        self.assertEqual(code, 5)
        self.assertIn(f"{target['pid']} pay expected 0 got 1", out)
        self.assertFalse(json.loads((self.run_dir / "summary.json").read_text())["verified"])

    def test_report_numbers_and_identifiers(self):
        write_calc(self.run_dir / "calc.csv", self.calc)
        c = self.summary["check"]
        good = (f"# 2026-04-30 퇴사 신호\n\n1. 자발적 퇴사자 {c['voluntary_leavers']}명 중 {c['recall']}명이 상·중이다 "
                f"({c['recall_pct']}%). 상 등급 배수 {c['lift']}.\n")
        (self.run_dir / "report.md").write_text(good, encoding="utf-8")
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir), "--report"])
        self.assertEqual(code, 0, out)
        (self.run_dir / "report.md").write_text(good + "\n추정 퇴사 확률 37.3%\n", encoding="utf-8")
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir), "--report"])
        self.assertEqual(code, 5)
        self.assertIn("37.3", out)
        with open(self.run_dir / "private" / "id_map.csv", encoding="utf-8") as f:
            idmap = list(csv.DictReader(f))
        (self.run_dir / "report.md").write_text(good + f"\n{idmap[0]['employee_number']}\n", encoding="utf-8")
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir), "--report"])
        self.assertEqual(code, 4)
        self.assertIn("report.md: employee number", out)
        (self.run_dir / "report.md").write_text(good, encoding="utf-8")

    def test_crlf_line_ends_are_a_difference(self):
        with open(self.run_dir / "calc.csv", "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=verify.CALC_HEADER)  # default line end \r\n
            w.writeheader()
            w.writerows(self.calc)
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir)])
        self.assertEqual(code, 5)
        self.assertIn("line ends must be", out)
        self.assertIn("calc.csv: 1 differences", out)

    def test_missing_workbook_is_refused(self):
        write_calc(self.run_dir / "calc.csv", self.calc)
        code, _, err = quiet(verify.main, ["--run", str(self.run_dir), "--report", "--input", "no-such.xlsx"])
        self.assertEqual(code, 2)
        self.assertIn("no such workbook", err)

    def test_previous_run_warning(self):
        prev = json.loads(json.dumps(self.summary))
        prev["indicators"]["pay_position"]["share_pct"] = self.summary["indicators"]["pay_position"]["share_pct"] - 6
        s = verify.summarize(self.manifest, self.tables, self.calc, self.detail, self.meta, prev)
        self.assertEqual(len(s["indicator_warnings"]), 1)
        self.assertTrue(s["indicator_warnings"][0].startswith("pay_position"))


class SettingsDocTest(unittest.TestCase):
    def test_every_table_field_is_in_the_input_schema(self):
        text = (INDICATORS.parent / "input-schema.md").read_text(encoding="utf-8")
        rows = set(re.findall(r"^\| `(\w+)` \| `(\w+)` \|", text, re.M))
        want = {(t, f) for t, spec in preprocess.TABLES.items() for f in spec}
        self.assertEqual(rows, want)

    def test_settings_table_matches_the_code(self):
        text = INDICATORS.read_text(encoding="utf-8")
        section = text[text.index("## 설정값"):]
        doc = dict(re.findall(r"^\| `(\w+)` \| ([^|]+?) \|$", section, re.M))
        self.assertEqual(set(doc), set(verify.SETTINGS))
        for k, v in verify.SETTINGS.items():
            if isinstance(v, str):
                self.assertEqual(doc[k], v, k)
            else:
                self.assertEqual(float(doc[k]), float(v), k)


def tables_for(people, **rest):
    names = ("reviews", "promotion_actions", "promotion_reviews", "pay", "raises", "overtime", "exits")
    t = {"people": people}
    t.update({n: rest.get(n, []) for n in names})
    return {"reference_date": "2026-04-30", "unmapped": [], "grades_possible": True}, t


def person(pid, hire="2020-01-01", status="재직", ced=""):
    return {"pid": pid, "division": "D", "team": "T", "hire_date": hire, "employment_status": status,
            "contract_end_date": ced}


def pay_row(pid, base, lo=90, hi=110):
    return {"pid": pid, "effective_from": "2025-01-01", "effective_to": "", "base": str(base),
            "band_min": str(lo), "band_max": str(hi)}


def ot_rows(pid, recent, earlier, absent=0):
    months = verify.month_keys(verify.d("2026-04-30"), 9)
    vals = [recent] * 3 + [earlier] * 6
    return [{"pid": pid, "month": m, "overtime_hours": str(v), "absent_days": str(absent if i == 0 else 0)}
            for i, (m, v) in enumerate(zip(months, vals))]


class RuleTest(unittest.TestCase):
    def calc(self, manifest, tables):
        rows, detail, meta = verify.compute(manifest, tables)
        return {r["pid"]: r for r in rows}

    def test_scope(self):
        m, t = tables_for([person("P-1", status="휴직"), person("P-2", ced="2026-07-29"),
                           person("P-3", ced="2026-07-30"), person("P-4")],
                          pay=[pay_row(p, 100) for p in ("P-1", "P-2", "P-3", "P-4")])
        r = self.calc(m, t)
        self.assertEqual([r[p]["scope"] for p in ("P-1", "P-2", "P-3", "P-4")], ["대상 아님", "대상 아님", "대상", "대상"])
        self.assertEqual(r["P-1"]["grade"], "")

    def test_overtime_boundary_is_exact(self):
        # recent mean 8.0, earlier mean 6.0: +2.0 hours and +33%; written with tenths that floats cannot hold
        recent = [7.9, 8.0, 8.1]
        earlier = [5.9, 6.1, 5.8, 6.2, 6.0, 6.0]
        months = verify.month_keys(verify.d("2026-04-30"), 9)
        rows = [{"pid": "P-1", "month": m, "overtime_hours": str(v), "absent_days": "0"}
                for m, v in zip(months, recent + earlier)]
        m, t = tables_for([person("P-1")], pay=[pay_row("P-1", 100)], overtime=rows)
        self.assertEqual(self.calc(m, t)["P-1"]["workload"], "1")

    def test_lost_and_not_applicable(self):
        rv = [{"pid": "X", "cycle": c, "status": "확정", "final_rating": "B", "finalized_at": f}
              for c, f in (("2025-H1", "2025-07-20"), ("2025-H2", "2026-01-20"))]
        m, t = tables_for([person("P-1"), person("P-2", hire="2026-03-01")],
                          reviews=[dict(rv[0], pid="X"), dict(rv[1], pid="X")],
                          pay=[pay_row("P-1", 100), pay_row("P-2", 100)],
                          overtime=ot_rows("P-1", 5, 5)[:1])
        r = self.calc(m, t)
        self.assertEqual(r["P-1"]["rating"], "LOST")      # employed through two finished cycles, no reviews
        self.assertEqual(r["P-1"]["workload"], "LOST")    # employed all nine months, one value
        self.assertEqual(r["P-1"]["risk_grade"], "미정")
        self.assertEqual(r["P-2"]["rating"], "NA")        # hired after both cycles started
        self.assertEqual(r["P-2"]["workload"], "NA")

    def test_grades_cap_and_talent(self):
        people = [person(f"P-{i:02d}", hire="2020-01-01") for i in range(1, 21)]
        pays = [pay_row(p["pid"], 80) for p in people]            # pay fires for everyone
        rv = []
        for p in people:                                          # rating fires for everyone (A then B)
            rv += [{"pid": p["pid"], "cycle": "2025-H1", "status": "확정", "final_rating": "A", "finalized_at": "2025-07-20"},
                   {"pid": p["pid"], "cycle": "2025-H2", "status": "확정", "final_rating": "B", "finalized_at": "2026-01-20"}]
        ots = [row for p in people for row in ot_rows(p["pid"], 5, 5)]
        m, t = tables_for(people, pay=pays, reviews=rv, overtime=ots)
        r = self.calc(m, t)
        # growth fires (no promotion since 2020), so 3 of 4 judged fire: all would be 상; the cap keeps 2 (10% of 20)
        self.assertEqual(sum(x["risk_grade"] == "상" for x in r.values()), 2)
        self.assertEqual([p for p, x in sorted(r.items()) if x["risk_grade"] == "상"], ["P-01", "P-02"])
        # talent: latest A with a raise below 3% lifts 하 to 중
        p = person("P-1")
        m, t = tables_for([p], pay=[pay_row("P-1", 100)], overtime=ot_rows("P-1", 5, 5),
                          promotion_actions=[{"pid": "P-1", "effective_date": "2025-12-01"}],
                          reviews=[{"pid": "P-1", "cycle": "2025-H2", "status": "확정", "final_rating": "A", "finalized_at": "2026-01-20"}],
                          raises=[{"pid": "P-1", "effective_from": "2026-03-01", "change_pct": "2.5"}])
        r = self.calc(m, t)["P-1"]
        self.assertEqual((r["risk_grade"], r["grade"], r["labels"]), ("하", "중", "보상 점검 대상"))

    def test_absence_label_does_not_change_the_grade(self):
        m, t = tables_for([person("P-1")], pay=[pay_row("P-1", 100)], overtime=ot_rows("P-1", 5, 5, absent=1),
                          promotion_actions=[{"pid": "P-1", "effective_date": "2025-12-01"}])
        r = self.calc(m, t)["P-1"]
        self.assertEqual((r["risk_grade"], r["grade"], r["labels"]), ("하", "하", "근태 확인"))


if __name__ == "__main__":
    unittest.main()
