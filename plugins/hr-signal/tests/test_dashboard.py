"""Tests for make_dashboard.py (plan step 6). Run from the plugin folder:

    python3 -B -m unittest discover -s tests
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
sys.path.insert(0, str(PLUGIN / "skills" / "find-attrition-signals" / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "make-signal-dashboard" / "scripts"))

import make_dashboard  # noqa: E402
import preprocess  # noqa: E402
import verify  # noqa: E402

FIXTURE = PLUGIN / "evals" / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
MAPPING = PLUGIN / "tests" / "fixture_mapping.json"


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


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hr-signal-dash-"))
        code, _, err = quiet(preprocess.main, ["apply", "--input", str(FIXTURE), "--mapping", str(MAPPING),
                                               "--out", str(self.tmp)])
        assert code == 0, err
        self.run_dir = self.tmp / "2026-04-30"
        m, t = verify.load_run(self.run_dir)
        self.calc, _, _ = verify.compute(m, t)
        write_calc(self.run_dir / "calc.csv", self.calc)
        code, out, _ = quiet(verify.main, ["--run", str(self.run_dir)])
        assert code == 0, out

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, *extra):
        return quiet(make_dashboard.main, ["--run", str(self.run_dir), *extra])

    def test_pages_are_written_with_the_counts_of_calc_csv(self):
        code, out, err = self.build()
        self.assertEqual(code, 0, err)
        share = (self.run_dir / "dashboard_share.html").read_text(encoding="utf-8")
        hr = (self.run_dir / "private" / "dashboard_hr.html").read_text(encoding="utf-8")
        self.assertEqual((self.run_dir / "private" / "dashboard_hr.html").stat().st_mode & 0o777, 0o600)
        d = make_dashboard.embedded(share)
        self.assertEqual({g: d["totals"][g] for g in ("상", "중", "하", "미정")}, {"상": 10, "중": 88, "하": 79, "미정": 0})
        self.assertEqual(d["totals"]["보상 점검 대상"], 14)
        self.assertEqual(d["totals"]["근태 확인"], 41)
        self.assertEqual(sum(t["in_scope"] for t in d["teams"]), 177)
        self.assertEqual(hr.count("<tr data-grade="), 186)
        self.assertIn("44명 중 33명", share)

    def test_shared_page_has_no_pseudonym_or_employee_number(self):
        self.assertEqual(self.build()[0], 0)
        share = (self.run_dir / "dashboard_share.html").read_text(encoding="utf-8")
        hr = (self.run_dir / "private" / "dashboard_hr.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\bP-\d+", share))
        self.assertIsNotNone(re.search(r"\bP-\d+", hr))
        with open(self.run_dir / "private" / "id_map.csv", encoding="utf-8") as f:
            ids = {r["employee_number"] for r in csv.DictReader(f)}
        for text in (share, hr):
            self.assertFalse(ids & set(re.findall(r"[\w.]+", text)))
        self.assertNotIn("http", share.lower().replace("http-equiv", ""))

    def test_refuses_an_unverified_or_changed_calc(self):
        rows = [dict(r) for r in self.calc]
        target = next(r for r in rows if r["scope"] == "대상" and r["pay"] == "0")
        target["pay"] = "1"
        write_calc(self.run_dir / "calc.csv", rows)
        code, _, err = self.build()
        self.assertEqual(code, 2)
        self.assertIn("changed after verify.py", err)
        quiet(verify.main, ["--run", str(self.run_dir)])  # now verify reports a difference
        code, _, err = self.build()
        self.assertEqual(code, 2)
        self.assertIn("did not pass", err)
        self.assertFalse((self.run_dir / "dashboard_share.html").exists())

    def test_existing_pages_need_overwrite(self):
        self.assertEqual(self.build()[0], 0)
        self.assertEqual(self.build()[0], 2)
        self.assertEqual(self.build("--overwrite")[0], 0)

    def test_check_catches_a_leak(self):
        rows, summary, ids = make_dashboard.load(self.run_dir)
        share, hr = make_dashboard.share_html(summary, rows), make_dashboard.hr_html(summary, rows)
        leaked = share.replace("</h1>", f" {rows[0]['pid']} {sorted(ids)[0]}</h1>")
        problems = make_dashboard.check_pages(leaked, hr, rows, summary, ids)
        self.assertIn("dashboard_share.html: pseudonym", problems)
        self.assertIn("dashboard_share.html: employee number", problems)
        wrong = json.loads(json.dumps(make_dashboard.embedded(share)))
        wrong["totals"]["상"] += 1
        bad = re.sub(r'(<script type="application/json" id="data">).*?(</script>)',
                     lambda m: m.group(1) + json.dumps(wrong, ensure_ascii=False) + m.group(2), share, flags=re.S)
        self.assertIn("dashboard_share.html: counts differ from calc.csv",
                      make_dashboard.check_pages(bad, hr, rows, summary, ids))


if __name__ == "__main__":
    unittest.main()
