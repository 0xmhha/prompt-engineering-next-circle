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
    def test_private_folder_is_denied(self) -> None:
        for compact in (True, False):
            with self.subTest(compact=compact):
                self.assertIn("hr-risk-private", decide("cat out/hr-plugin/hr-risk-private/r/대응표.csv", AGENT, compact=compact) or "")

    def test_workbook_outside_out_is_denied(self) -> None:
        for command in ("python3 x.py assets/hr-plugin/src.xlsx", "python3 x.py '/Users/a/b c/src.xlsx'", "cp ~/src.xlsx out/hr-plugin/r/"):
            with self.subTest(command=command):
                self.assertIsNotNone(decide(command, AGENT))

    def test_workbooks_under_out_pass(self) -> None:
        command = "python3 x.py /w/out/hr-plugin/monthly-report/r/00_masked_input.xlsx /w/out/hr-plugin/monthly-report/r/결과.xlsx"
        self.assertIsNone(decide(command, AGENT))

    def test_script_that_names_the_source_is_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "peek.py").write_text("SRC = '/data/hr_fixture.xlsx'\n", encoding="utf-8")
            (folder / "fine.py").write_text("SRC = '/w/out/hr-plugin/r/00_masked_input.xlsx'\n", encoding="utf-8")
            self.assertIsNotNone(decide("python3 peek.py", AGENT, cwd=folder))
            self.assertIsNotNone(decide(f"python3 {folder / 'peek.py'}", AGENT))
            self.assertIsNone(decide("python3 fine.py", AGENT, cwd=folder))

    def test_plugin_scripts_are_not_read(self) -> None:
        # The plugin's own scripts mention source workbooks in their help text.
        script = PLUGIN / "hr-risk" / "references" / "mask_input.py"
        self.assertIsNone(decide(f"python3 -IB {script} --help", AGENT))

    def test_other_agents_and_the_main_session_are_not_checked(self) -> None:
        for agent in (None, "general-purpose", "other-plugin:hr-plugin:x"):
            with self.subTest(agent=agent):
                self.assertIsNone(decide("python3 x.py assets/src.xlsx", agent))


if __name__ == "__main__":
    unittest.main()
