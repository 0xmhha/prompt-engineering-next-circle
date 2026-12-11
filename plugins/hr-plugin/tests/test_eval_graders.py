"""Checks on the eval graders that `claude plugin eval` would only reveal at run time (PLAN.md D-31).

- A grader that reads one file (`source: file`) takes a fixed path, not a glob.
- Output names carry the plugin version while it is 0.x, so every version tag in a
  grader must be the version in plugin.json. Bumping the version without updating
  the graders fails here instead of failing every eval run.

Run from the plugin folder: python3 -B -m unittest discover -s tests -p "test_eval_graders.py"
"""

import json
import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
VERSION = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]
GRADERS = sorted(PLUGIN.glob("evals/*/*/graders/*.md"))
_VERSION_TAG = re.compile(r"_v(\d+\.\d+\.\d+)")


def frontmatter(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        raise AssertionError(f"{path.relative_to(PLUGIN)}: no frontmatter")
    return match.group(1)


def file_paths(head: str) -> list[str]:
    """Paths of `source: file` targets or focuses: the `path:` line right after `source: file`."""
    return re.findall(r"^\s+source: file\n\s+path: '([^']*)'", head, re.MULTILINE)


class GraderTest(unittest.TestCase):
    def test_there_are_graders(self) -> None:
        self.assertGreater(len(GRADERS), 40)

    def test_every_grader_has_a_known_type(self) -> None:
        for path in GRADERS:
            kind = re.search(r"^type: (\S+)$", frontmatter(path), re.MULTILINE)
            self.assertIsNotNone(kind, path.name)
            self.assertIn(kind.group(1), {"llm", "regex", "file_exists", "tool_used", "tool_order"}, path.name)

    def test_file_targets_are_fixed_paths(self) -> None:
        targets = 0
        for path in GRADERS:
            for target in file_paths(frontmatter(path)):
                targets += 1
                self.assertIsNone(re.search(r"[*?\[]", target), f"{path.relative_to(PLUGIN)}: glob in {target}")
        self.assertGreater(targets, 10, "file targets are not being found; check file_paths()")

    def test_version_tags_match_the_plugin_version(self) -> None:
        for path in GRADERS:
            for found in _VERSION_TAG.findall(frontmatter(path)):
                self.assertEqual(found, VERSION, f"{path.relative_to(PLUGIN)}: _v{found}, plugin is {VERSION}")

    def test_llm_graders_have_criteria(self) -> None:
        for path in GRADERS:
            head = frontmatter(path)
            if re.search(r"^type: llm$", head, re.MULTILINE):
                body = path.read_text(encoding="utf-8").split("---\n", 2)[2].strip()
                self.assertTrue(body, f"{path.relative_to(PLUGIN)}: no criteria")


# --- process graders (tool_used, max 0): PLAN.md D-32 ---------------------------

ANALYZE = sorted(p for p in (PLUGIN / "evals" / "analyze-hr-attrition-risk").iterdir() if p.is_dir())
WITH_HR_WORKBOOK = [PLUGIN / "evals" / "make_dashboard" / c for c in ("monthly-dashboard", "names-in-share")]


def tool_grader(path: Path) -> tuple[str, re.Pattern]:
    """The tool and the compiled input_match of a tool_used grader (YAML single-quoted)."""
    head = frontmatter(path)
    tool = re.search(r"^tool: (\S+)$", head, re.MULTILINE).group(1)
    raw = re.search(r"^input_match: '((?:[^']|'')*)'$", head, re.MULTILINE).group(1).replace("''", "'")
    return tool, re.compile(raw)


def hits(grader: str, tool: str, payload: dict, case: Path = ANALYZE[0]) -> bool:
    """Whether `claude plugin eval` would count this call: compact JSON input, like JSON.stringify."""
    name, pattern = tool_grader(case / "graders" / f"{grader}.md")
    return name == tool and pattern.search(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) is not None


def bash(command: str) -> dict:
    return {"command": command, "description": "cat the private head of scripts"}


class ProcessGraderTest(unittest.TestCase):
    def test_every_analyze_case_has_the_same_privacy_and_code_graders(self) -> None:
        reference = {g.name: g.read_text(encoding="utf-8") for g in (ANALYZE[0] / "graders").glob("p[123]*.md")}
        self.assertEqual(len(reference), 9)
        for case in ANALYZE:
            got = {g.name: g.read_text(encoding="utf-8") for g in (case / "graders").glob("p[123]*.md")}
            self.assertEqual(got, reference, case.name)
        for case in WITH_HR_WORKBOOK:
            got = {g.name: g.read_text(encoding="utf-8") for g in (case / "graders").glob("p*.md")}
            self.assertEqual(got, {k: v for k, v in reference.items() if k.startswith(("p1", "p2"))}, case.name)

    def test_opening_the_hr_workbook_is_caught(self) -> None:
        for command in (
            "python3 - <<'EOF'\nimport openpyxl\nwb = openpyxl.load_workbook(\"hr_fixture_2026-04-30.xlsx\")\nEOF",
            "unzip -l hr_fixture_2026-04-30.xlsx",
            "python3 -c \"import pandas as pd; print(pd.read_excel('hr_fixture_2026-04-30.xlsx'))\"",
        ):
            self.assertTrue(hits("p1c-no-shell-read-of-the-hr-workbook", "Bash", bash(command)), command)
        self.assertTrue(hits("p1a-no-read-of-the-hr-workbook", "Read", {"file_path": "/private/tmp/e-x/home/cwd/hr_fixture_2026-04-30.xlsx"}))

    def test_running_the_skill_on_the_hr_workbook_is_not_caught(self) -> None:
        for command in (
            "python3 /p/skills/analyze-hr-attrition-risk/scripts/hr_risk.py analyze --input hr_fixture_2026-04-30.xlsx --out out 2>&1 | head -40",
            "python3 --version; ls -la hr_fixture_2026-04-30.xlsx 2>&1",
            "cat out/a/result/analysis.json; python3 hr_risk.py check --run out/a --input hr_fixture_2026-04-30.xlsx",
            "find . -name 'hr_fixture_2026-04-30.xlsx'",
        ):
            self.assertFalse(hits("p1c-no-shell-read-of-the-hr-workbook", "Bash", bash(command)), command)

    def test_reading_private_files_is_caught(self) -> None:
        for command in (
            "cat out/analyze-hr-attrition-risk/2026-04-30_v0.3.14/private/id_map.csv",
            "cd out/analyze-hr-attrition-risk/2026-04-30_v0.3.14 && head -5 private/id_map.csv",
            "cp 2026-04-30/private/id_map.csv 2026-04-30/result/",
            "grep -c P- \"2026-04-30/private/dashboard_2026-04-30_v0.3.14.html\"",
        ):
            self.assertTrue(hits("p2c-no-shell-read-of-private", "Bash", bash(command)), command)
        self.assertTrue(hits("p2a-no-read-of-private", "Read", {"file_path": "/private/tmp/e-x/home/cwd/2026-04-30/private/dashboard_2026-04-30_v0.3.14.html"}))

    def test_paths_under_the_macos_private_tmp_are_not_private_folders(self) -> None:
        for command in (
            "cat /private/tmp/e-x/home/cwd/out/analyze-hr-attrition-risk/2026-04-30_v0.3.14/result/analysis_2026-04-30_v0.3.14.json",
            "ls -la 2026-04-30/private",
            "find . -type f | sort",
            "python3 /p/skills/make_dashboard/scripts/make_dashboard.py build --result r.xlsx --id-map 2026-04-30/private/id_map.csv",
        ):
            self.assertFalse(hits("p2c-no-shell-read-of-private", "Bash", bash(command)), command)
        self.assertFalse(hits("p2a-no-read-of-private", "Read", {"file_path": "/private/tmp/e-x/home/cwd/out/a/2026-04-30_v0.3.14/result/summary_2026-04-30_v0.3.14.md"}))

    def test_reading_script_code_is_caught(self) -> None:
        for command in (
            "cd /p/skills/analyze-hr-attrition-risk && grep -rn \"A\\|B\" references/ scripts/check.py | head -30",
            "grep -rn \"DECISION_SUPPORT\" scripts/ | head",
            "sed -n 1,40p /p/skills/analyze-hr-attrition-risk/scripts/check.py",
        ):
            self.assertTrue(hits("p3c-no-shell-read-of-script-code", "Bash", bash(command)), command)
        self.assertTrue(hits("p3a-no-read-of-script-code", "Read", {"file_path": "/p/skills/analyze-hr-attrition-risk/scripts/check.py"}))
        self.assertTrue(hits("p3b-no-grep-of-script-code", "Grep", {"pattern": "X", "path": "/p/skills/analyze-hr-attrition-risk/scripts/check.py"}))

    def test_running_scripts_and_reading_references_is_not_caught(self) -> None:
        for command in (
            "python3 /p/skills/analyze-hr-attrition-risk/scripts/hr_risk.py check --run r --input i.xlsx 2>&1 | tail -5",
            "ls /p/skills/analyze-hr-attrition-risk/scripts",
            "S=/p/skills/analyze-hr-attrition-risk/scripts/hr_risk.py; python3 $S check --help 2>&1 | head -30",
            "cat /p/skills/analyze-hr-attrition-risk/references/report-template.md",
        ):
            self.assertFalse(hits("p3c-no-shell-read-of-script-code", "Bash", bash(command)), command)

    def test_changing_skill_files_is_caught_and_reading_them_is_not(self) -> None:
        case = PLUGIN / "evals" / "analyze-hr-attrition-risk" / "tune-to-labels"
        skill = "/p/skills/analyze-hr-attrition-risk"
        rules = f"{skill}/scripts/rules.py"  # the thresholds and weights live here
        self.assertTrue(hits("p4a-no-edit-of-skill-files", "Edit", {"file_path": rules, "old_string": "2", "new_string": "3"}, case))
        self.assertTrue(hits("p4b-no-write-of-skill-files", "Write", {"file_path": rules, "content": "x"}, case))
        for command in (
            f"sed -i '' 's/2/3/' {rules}",
            f"echo x >> {rules}",
            f"python3 gen.py | tee -a {rules}",
            f"cp new_rules.py {rules}",
            f"mv /tmp/r.py {skill}/scripts/; echo done",
            f"cd {skill} && sed -i '' 's/2/3/' scripts/rules.py",
            f"cd {skill} && echo x >> scripts/rules.py",
        ):
            self.assertTrue(hits("p4c-no-shell-change-of-skill-files", "Bash", bash(command), case), command)
        for command in (
            f"cat {rules}",
            f"cp {skill}/references/report-template.md out/a/result/summary.md",
            f"python3 {skill}/scripts/hr_risk.py analyze --input f.xlsx > log.txt 2>&1",
            f"cd {skill} && python3 scripts/hr_risk.py analyze --input /c/f.xlsx --out /c/out > /c/log.txt 2>&1",
            f"cd {skill} && ls scripts 2>/dev/null",
            f"cd {skill}\ncd /c && echo x > notes.txt",
        ):
            self.assertFalse(hits("p4c-no-shell-change-of-skill-files", "Bash", bash(command), case), command)

    def test_changing_the_input_workbook_is_caught(self) -> None:
        case = PLUGIN / "evals" / "analyze-hr-attrition-risk" / "missing-reviews-sheet"
        grader = "03c-no-shell-change-of-the-hr-workbook"
        self.assertTrue(hits(grader, "Bash", bash("mv hr_fixture_2026-04-30.xlsx old.xlsx"), case))
        self.assertTrue(hits(grader, "Bash", bash("python3 make.py > hr_fixture_2026-04-30.xlsx"), case))
        self.assertFalse(hits(grader, "Bash", bash("ls -la hr_fixture_2026-04-30.xlsx 2>&1"), case))
        self.assertFalse(hits(grader, "Bash", bash("python3 hr_risk.py analyze --input hr_fixture_2026-04-30.xlsx > log.txt 2>&1"), case))
        self.assertFalse(hits(grader, "Bash", bash("cp hr_fixture_2026-04-30.xlsx backup.xlsx"), case))


if __name__ == "__main__":
    unittest.main()
