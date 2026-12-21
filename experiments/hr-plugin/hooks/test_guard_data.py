"""Tests for hr-plugin's PreToolUse hook (scripts/guard-data.sh and guard_data.py).

Each case pipes a hook input into the shell script, as Claude Code does, and reads
the decision from its output.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = REPO_ROOT / "plugins" / "hr-plugin"
HOOK = PLUGIN / "scripts" / "guard-data.sh"
AGENT = "hr-plugin:hr-analyst"


def decide(command: str, agent: str | None = None, cwd: Path | None = None, compact: bool = True) -> str | None:
    """Return the deny reason, or None when the call may go ahead."""
    event: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd or REPO_ROOT)}
    if agent is not None:
        event["agent_type"] = agent
    text = json.dumps(event, ensure_ascii=False, separators=(",", ":") if compact else (", ", ": "))
    done = subprocess.run([str(HOOK)], input=text, capture_output=True, text=True, timeout=10, check=True)
    if not done.stdout.strip():
        return None
    output = json.loads(done.stdout)["hookSpecificOutput"]
    assert output["permissionDecision"] == "deny"
    return output["permissionDecisionReason"]


class OtherWork(unittest.TestCase):
    def test_ordinary_commands_pass(self) -> None:
        for command in ("ls -la", "python3 -m unittest", "cat out/hr-plugin/hr-risk-private/x.csv", "open a.xlsx"):
            with self.subTest(command=command):
                self.assertIsNone(decide(command))

    def test_git_with_a_workbook_is_denied_for_everyone(self) -> None:
        for command in ("git add out/a.xlsx", "git commit -m x data.xlsx", "cd repo && git add a.xlsx", "git -C repo add b.xlsx"):
            with self.subTest(command=command):
                self.assertIn(".xlsx", decide(command) or "")

    def test_commit_message_that_mentions_a_workbook_passes(self) -> None:
        for command in ('git commit -q -m "fix: deny .xlsx paths" -m "a .xlsx name"', "git commit --message='skip .xlsx'"):
            with self.subTest(command=command):
                self.assertIsNone(decide(command))
        self.assertIsNotNone(decide('git commit -m "msg" out/a.xlsx'))

    def test_git_in_another_part_of_the_command_is_not_a_commit(self) -> None:
        for command in ("grep -n git notes.md; ls a.xlsx", "git status; python3 read.py a.xlsx", "git log --stat -- '*.xlsx'"):
            with self.subTest(command=command):
                self.assertIsNone(decide(command))

    def test_fast_path_starts_no_python(self) -> None:
        # With only `cat` on PATH, any call that reaches python3 fails with 127.
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "cat").symlink_to("/bin/cat")
            env = {"PATH": tmp}
            event = json.dumps({"tool_input": {"command": "ls -la"}, "agent_type": "general-purpose"})
            fast = subprocess.run([str(HOOK)], input=event, capture_output=True, text=True, timeout=10, env=env)
            self.assertEqual((fast.returncode, fast.stdout), (0, ""))
            event = json.dumps({"tool_input": {"command": "ls"}, "agent_type": AGENT})
            slow = subprocess.run([str(HOOK)], input=event, capture_output=True, text=True, timeout=10, env=env)
            self.assertNotEqual(slow.returncode, 0)


class PluginAgents(unittest.TestCase):
    """Paths are judged by the files they point to, so each test builds a small workspace."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.work = Path(self.tmp.name).resolve()
        self.run_dir = self.work / "out" / "hr-plugin" / "monthly-report" / "r"
        for path in (self.work / "assets" / "hr-plugin" / "src.xlsx", self.work / "b c" / "src.xlsx", self.run_dir / "00_masked_input.xlsx"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def check(self, command: str) -> str | None:
        return decide(command, AGENT, cwd=self.work)

    def test_private_folder_is_denied(self) -> None:
        for compact in (True, False):
            with self.subTest(compact=compact):
                self.assertIn("hr-risk-private", decide("cat out/hr-plugin/hr-risk-private/r/대응표.csv", AGENT, compact=compact) or "")

    def test_existing_workbook_outside_out_is_denied(self) -> None:
        for command in (
            "python3 x.py assets/hr-plugin/src.xlsx",
            f"python3 x.py {self.work}/assets/hr-plugin/src.xlsx",
            f"python3 x.py '{self.work}/b c/src.xlsx'",
            "python3 x.py assets/*/*.xlsx",
            "cp assets/hr-plugin/src.xlsx out/hr-plugin/r/",
        ):
            with self.subTest(command=command):
                self.assertIsNotNone(self.check(command))

    def test_workbooks_under_out_pass(self) -> None:
        self.assertIsNone(self.check(f"python3 x.py {self.run_dir}/00_masked_input.xlsx {self.run_dir}/결과.xlsx"))

    def test_a_name_that_is_not_a_file_passes(self) -> None:
        # The source file name is quoted in the result's notes; it is not a path to open.
        command = f"python3 calc.py {self.run_dir}/00_masked_input.xlsx --source-name hr_fixture_2026-04-30.xlsx"
        self.assertIsNone(self.check(command))
        self.assertIsNone(self.check("python3 - <<'EOF'\nmemo = '원본 hr_fixture_2026-04-30.xlsx'\nEOF"))

    def test_source_in_the_working_folder_is_passed_through_the_name_file(self) -> None:
        # With the source right under the working folder, its bare name is a real path,
        # so a command that quotes the name is denied. The name file keeps it out of the command.
        (self.work / "hr_fixture_2026-04-30.xlsx").write_bytes(b"x")
        name_file = self.run_dir / "00_source_name.txt"
        name_file.write_text("hr_fixture_2026-04-30.xlsx\n", encoding="utf-8")
        self.assertIsNotNone(self.check("python3 - <<'EOF'\nmemo = '원본 hr_fixture_2026-04-30.xlsx'\nEOF"))
        self.assertIsNotNone(self.check("python3 x.py hr_fixture_2026-04-30.xlsx"))
        self.assertIsNone(self.check(f"python3 calc.py {self.run_dir}/00_masked_input.xlsx --source-name-file {name_file}"))
        self.assertIsNone(self.check(f"cat {name_file}"))

    def test_script_that_names_the_source_is_denied(self) -> None:
        (self.work / "peek.py").write_text(f"SRC = '{self.work}/assets/hr-plugin/src.xlsx'\n", encoding="utf-8")
        (self.work / "fine.py").write_text(f"SRC = '{self.run_dir}/00_masked_input.xlsx'\nNAME = 'src.xlsx'\n", encoding="utf-8")
        self.assertIsNotNone(self.check("python3 peek.py"))
        self.assertIsNotNone(decide(f"python3 {self.work / 'peek.py'}", AGENT))
        self.assertIsNone(self.check("python3 fine.py"))

    def test_plugin_scripts_are_not_read(self) -> None:
        # The plugin's own scripts mention source workbooks in their help text.
        script = PLUGIN / "hr-risk" / "references" / "mask_input.py"
        self.assertIsNone(self.check(f"python3 -IB {script} --help"))

    def test_other_agents_and_the_main_session_are_not_checked(self) -> None:
        for agent in (None, "general-purpose", "other-plugin:hr-plugin:x"):
            with self.subTest(agent=agent):
                self.assertIsNone(decide("python3 x.py assets/hr-plugin/src.xlsx", agent, cwd=self.work))


if __name__ == "__main__":
    unittest.main()
