"""Tests for the verdict rule and for `run` with a stub `claude` (no cost, no network).

Run from tools/skill-ab: python3 -B -m unittest discover -s tests -v
"""

import csv
import json
import os
import random
import re
import stat
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

import blind  # noqa: E402
import experiment  # noqa: E402
import runner  # noqa: E402
import skill_ab  # noqa: E402
import snapshots  # noqa: E402
import verdict  # noqa: E402

# The stub stands in for `claude`. It logs its arguments, then writes the same
# JSON shape and kept-folder layout as `claude plugin eval --keep-temp`. A run
# of case "fix-me" passes only when the arm's SKILL.md says "fixed".
STUB = r'''
import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
if argv == ["--version"]:
    print("stub 0.0.0 (Claude Code)"); sys.exit(0)
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps(argv) + "\n")
def opt(name):
    return argv[argv.index(name) + 1]
arm = Path(argv[2]); suite = arm / opt("--eval-dir"); runs = int(opt("--runs"))
fixed = "fixed" in (arm / "skills" / "s" / "SKILL.md").read_text()
tmp = Path(os.environ["STUB_TMP"]); cases = []
for case_dir in sorted(p for p in suite.iterdir() if p.is_dir()):
    with_runs = []
    for n in range(runs):
        kept = tmp / f"e-{case_dir.name.replace('-', '')}{arm.name}{n}"
        cwd = kept / "sealed" / "home" / "cwd"
        (cwd / "out" / "private").mkdir(parents=True)
        (cwd / "in.txt").write_text("input")
        (cwd / "out" / "report.md").write_text("report")
        (cwd / "out" / "dash_v0.1.0.html").write_text("<p>plugin 0.1.0</p><script>document.title='x'</script>")
        (cwd / "out" / "private" / "id_map.csv").write_text("MARKER-NAME")
        (cwd / ".claude").mkdir()
        (cwd / ".claude" / "x").write_text("internal")
        (kept / "out").mkdir()
        trace = kept / "out" / "trace.jsonl"
        trace.write_text(json.dumps({"type": "result", "result": "done"}) + "\n")
        os.chmod(kept / "sealed", 0)
        passed = case_dir.name != "fix-me" or fixed
        with_runs.append({"passed": passed, "score": 1 if passed else 0.5, "costUsd": 0.01, "judgeCostUsd": 0.001,
                          "error": None, "tracePath": str(trace),
                          "graders": [{"name": "01-g", "passed": passed}]})
    cases.append({"name": case_dir.name, "dir": str(case_dir.relative_to(arm)), "arms": {"with": with_runs}})
Path(opt("--json")).write_text(json.dumps({"cases": cases}))
sys.exit(0 if all(r["passed"] for c in cases for r in c["arms"]["with"]) else 1)
'''


def make_plugin(root: Path, body: str, grader: str = "g", version: str = "0.1.0") -> Path:
    plugin = root / "demo"
    (plugin / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "demo", "version": version}))
    (plugin / "skills" / "s").mkdir(parents=True, exist_ok=True)
    (plugin / "skills" / "s" / "SKILL.md").write_text(body)
    for case in ("fix-me", "keep-me"):
        (plugin / "evals" / "s" / case / "graders").mkdir(parents=True, exist_ok=True)
        (plugin / "evals" / "s" / case / "prompt.md").write_text("Do it.\n\nInput files: in.txt\n")
        (plugin / "evals" / "s" / case / "graders" / "01-g.md").write_text(grader)
    return plugin


class VerdictTest(unittest.TestCase):
    def test_case_verdicts(self) -> None:
        self.assertEqual(verdict.case_verdict(3, 3, 3), verdict.TIE)
        self.assertEqual(verdict.case_verdict(0, 0, 3), verdict.HOLD)
        self.assertEqual(verdict.case_verdict(2, 2, 3), verdict.TIE_UNSTABLE)
        self.assertEqual(verdict.case_verdict(1, 3, 3), verdict.B_WINS)
        self.assertEqual(verdict.case_verdict(3, 2, 3), verdict.A_WINS)

    def test_adoption_rule(self) -> None:
        good = {"t": verdict.B_WINS, "r": verdict.TIE}
        self.assertTrue(verdict.adoption(good, ["t"], True)[0])
        self.assertFalse(verdict.adoption({**good, "r": verdict.A_WINS}, ["t"], True)[0])
        self.assertFalse(verdict.adoption({**good, "t": verdict.TIE_UNSTABLE}, ["t"], True)[0])
        self.assertFalse(verdict.adoption(good, ["t"], False)[0])


class RunTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.ws = self.root / "ws"
        self.log = self.root / "stub.log"
        (self.root / "kept").mkdir()
        stub = self.root / "claude"
        stub.write_text(f"#!{sys.executable} -B\n{STUB}")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
        self.claude = str(stub)
        self._env = {k: os.environ.get(k) for k in ("STUB_LOG", "STUB_TMP")}
        os.environ.update(STUB_LOG=str(self.log), STUB_TMP=str(self.root / "kept"))
        a_src = make_plugin(self.root / "a-src", "old", grader="old grader")
        self.a = snapshots.take(a_src, self.ws)
        self.b_src = make_plugin(self.root / "b-src", "fixed")

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        for path in self.root.rglob("*"):
            if path.is_dir() and not path.is_symlink():
                path.chmod(0o700)
        self._tmp.cleanup()

    def plan(self, **kw) -> experiment.Plan:
        args = {"case_glob": None, "targets": ["fix-me"], "model": "haiku"} | kw
        return experiment.plan(self.b_src, "s", self.a.id, None, self.ws, 3, allowed_roots=(self.root,), **args)

    def execute(self, p: experiment.Plan) -> Path:
        return experiment.execute(p, self.ws, 1.5, self.claude, random.Random(7), date(2026, 12, 11))

    def test_plan_counts_runs_and_refuses_unknown_targets(self) -> None:
        p = self.plan()
        self.assertEqual((p.cases, p.eval_runs), (["fix-me", "keep-me"], 12))
        self.assertIn("Eval runs to make: 12", p.text())
        with self.assertRaises(experiment.ExperimentError):
            self.plan(targets=["nope"])

    def test_plugins_from_outside_the_allowed_folder_are_refused(self) -> None:
        with self.assertRaises(experiment.ExperimentError):
            experiment.plan(self.b_src, "s", self.a.id, None, self.ws, 3, None, [], None, allowed_roots=(self.root / "a-src",))

    def test_run_writes_verdict_index_and_collected_runs(self) -> None:
        folder = self.execute(self.plan())
        b = snapshots.take(self.b_src, self.ws)
        self.assertEqual(folder, self.ws / "demo" / "s" / "ab" / f"2026-12-11_{self.a.content_hash[:8]}_vs_{b.content_hash[:8]}")
        meta = json.loads((folder / "meta.json").read_text())
        self.assertEqual(meta["verdicts"], {"fix-me": verdict.B_WINS, "keep-me": verdict.TIE})
        self.assertTrue(meta["adoption"]["may_adopt"])
        self.assertEqual(meta["cost_usd"], round(12 * 0.011, 4))
        self.assertIn("| fix-me | target | 0/3 | 3/3 | B wins |", (folder / "verdict.md").read_text())
        self.assertEqual(len((folder.parent / "INDEX.md").read_text().splitlines()), 5)

        arms = json.loads((folder / "arms.json").read_text())
        self.assertEqual(sorted(p.name for p in (folder / "arms").iterdir()), sorted([arms["A"], arms["B"]]))
        for name in (arms["A"], arms["B"]):
            self.assertEqual(len(name), 4)
            # Both arms run B's cases and graders.
            grader = folder / "arms" / name / "evals" / "s" / "fix-me" / "graders" / "01-g.md"
            self.assertEqual(grader.read_text(), "g")
        run = folder / "runs" / "fix-me" / arms["A"] / "r1"
        self.assertEqual(sorted(str(p.relative_to(run)) for p in run.rglob("*") if p.is_file()),
                         ["files/out/dash_v0.1.0.html", "files/out/report.md", "reply.md", "trace.jsonl"])  # fmt: skip
        self.assertEqual((run / "reply.md").read_text(), "done")
        self.assertEqual(list((self.root / "kept").iterdir()), [])

    def test_every_eval_command_is_unpublished_and_writes_outside_the_arm(self) -> None:
        folder = self.execute(self.plan(case_glob="fix-*"))
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(calls), 2)
        for argv in calls:
            self.assertIn("--no-publish", argv)
            self.assertEqual(argv[argv.index("--ablation") + 1], "none")
            self.assertEqual(argv[argv.index("--case") + 1], "fix-*")
            self.assertEqual(argv[argv.index("--max-cost-usd") + 1], "1.5")
            arm, out = Path(argv[2]), Path(argv[argv.index("--output-dir") + 1])
            self.assertNotIn(arm, out.parents)
            self.assertEqual(out.parent, folder / "layer2")

    def test_a_second_run_gets_a_numbered_folder(self) -> None:
        first = self.execute(self.plan())
        second = self.execute(self.plan())
        self.assertEqual(second.name, first.name + "-r2")
        self.assertEqual(len((first.parent / "INDEX.md").read_text().splitlines()), 6)

    def test_cli_dry_run_runs_nothing(self) -> None:
        argv = ["--workspace", str(self.ws), "run", "--plugin", str(self.b_src), "--skill", "s", "--a", self.a.id,
                "--dry-run", "--claude", self.claude]  # fmt: skip
        # Outside the repository and not trusted: refused.
        self.assertEqual(skill_ab.main(argv), 2)
        self.assertEqual(skill_ab.main([*argv, "--trust-source", str(self.root)]), 0)
        self.assertFalse(self.log.exists())
        self.assertFalse((self.ws / "demo" / "s").exists())


class BlindTest(RunTest):
    def test_blind_page_hides_arms_and_versions_and_loads_nothing(self) -> None:
        folder = self.execute(self.plan())
        page = (folder / "blind.html").read_text()
        arms = json.loads((folder / "arms.json").read_text())
        for arm in (arms["A"], arms["B"]):
            self.assertNotIn(f"/{arm}/", page)
            self.assertNotIn(f'"{arm}"', page)
        self.assertNotIn("0.1.0", page)
        self.assertNotIn("MARKER-NAME", page)
        self.assertIsNone(re.search(r"(src|href)\s*=\s*[\"']?https?:|url\(\s*https?:", page))
        self.assertIn("connect-src 'none'", page)
        self.assertEqual(len(blind.pairs(folder)), 6)

    def test_reveal_maps_sides_back_and_replaces_its_section(self) -> None:
        folder = self.execute(self.plan())
        arms = json.loads((folder / "arms.json").read_text())
        votes = self.root / "votes.csv"
        with votes.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["pair", "case", "run", "vote", "note"])
            for pair in blind.pairs(folder):
                if pair.case == "fix-me":
                    writer.writerow([pair.id, pair.case, pair.run, "왼쪽" if pair.left == arms["B"] else "오른쪽", ""])
                elif pair.run == "r1":
                    writer.writerow([pair.id, pair.case, pair.run, "동률", "same, says \"ok\""])
        result = blind.reveal(folder, votes)
        self.assertEqual(result["cases"]["fix-me"], {"A": 0, "B": 3, "tie": 0, "pairs": 3})
        self.assertEqual(result["cases"]["keep-me"], {"A": 0, "B": 0, "tie": 1, "pairs": 3})
        blind.reveal(folder, votes)
        text = (folder / "verdict.md").read_text()
        self.assertEqual(text.count(blind.SECTION), 1)
        self.assertIn("| fix-me | 3 | 0 | 3 | 0 | 0 |", text)
        self.assertIn("| keep-me | 3 | 0 | 0 | 1 | 2 |", text)
        self.assertIn("## Adoption", text)

    def test_reveal_refuses_votes_from_another_page(self) -> None:
        folder = self.execute(self.plan())
        votes = self.root / "votes.csv"
        votes.write_text("pair,vote\npair-99,왼쪽\n", encoding="utf-8")
        with self.assertRaises(blind.BlindError):
            blind.reveal(folder, votes)


class RetargetTest(RunTest):
    def test_a_graders_name_a_version_and_b_graders_stay(self) -> None:
        grader = "---\ntype: regex\npattern: x\ntarget:\n  source: file\n  path: 'out/r_v0.1.0/s_v0.1.0.md'\n---\n"
        self.b_src = make_plugin(self.root / "b2-src", "fixed", grader=grader)
        self.a = snapshots.take(make_plugin(self.root / "a2-src", "old", version="0.0.9"), self.ws)
        folder = self.execute(self.plan())
        arms = json.loads((folder / "arms.json").read_text())
        path = Path("evals/s/fix-me/graders/01-g.md")
        self.assertIn("'out/r_v0.0.9/s_v0.0.9.md'", (folder / "arms" / arms["A"] / path).read_text())
        self.assertIn("'out/r_v0.1.0/s_v0.1.0.md'", (folder / "arms" / arms["B"] / path).read_text())
        meta = json.loads((folder / "meta.json").read_text())
        self.assertEqual(meta["grader_version_tags_retargeted"], {"A": 4, "B": 0})
        self.assertFalse(meta["suite_changed_during_run"])
        self.assertIn("changed from 0.1.0 to 0.0.9: 4", (folder / "verdict.md").read_text())

    def test_retarget_leaves_longer_versions_alone(self) -> None:
        suite = self.root / "suite" / "c" / "graders"
        suite.mkdir(parents=True)
        (suite / "g.md").write_text("a_v0.1.0 b_v0.1.01 c_v0.1.0-r2")
        self.assertEqual(experiment.retarget_versions(self.root / "suite", "0.1.0", "0.2.0"), 2)
        self.assertEqual((suite / "g.md").read_text(), "a_v0.2.0 b_v0.1.01 c_v0.2.0-r2")


class CollectTest(unittest.TestCase):
    def test_an_unexpected_kept_folder_is_not_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "home" / "out" / "trace.jsonl"
            trace.parent.mkdir(parents=True)
            trace.write_text("")
            with self.assertRaises(runner.RunnerError):
                runner.collect({"tracePath": str(trace)}, Path(tmp), Path(tmp) / "into")
            self.assertTrue(trace.exists())


if __name__ == "__main__":
    unittest.main()
