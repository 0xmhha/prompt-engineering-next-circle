"""Tests for run.py's command line and transcript parsing."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

import run


class RunTest(unittest.TestCase):
    def test_command_isolates_settings_and_caps_cost(self) -> None:
        command = run.build_command("claude", "claude-opus-5-5", "prompt", 4.0)
        self.assertEqual(command[command.index("--setting-sources") + 1], "project")
        self.assertEqual(command[command.index("--max-budget-usd") + 1], "4.00")
        self.assertIn("Skill", command)

    def test_prompt_calls_the_skill_directly(self) -> None:
        self.assertEqual(run.PROMPT_TEMPLATE.format(fixture="/x.xlsx"), "/hr-plugin:hr-risk /x.xlsx")

    def test_workdir_is_outside_home_and_env_is_clean(self) -> None:
        folder = run.isolated_workdir()
        self.addCleanup(folder.rmdir)
        self.assertFalse(folder.is_relative_to(Path.home().resolve()))
        with mock.patch.dict("os.environ", {"CLAUDE_EFFORT": "low"}):
            self.assertNotIn("CLAUDE_EFFORT", run.child_env())

    def test_batch_size_stays_under_the_cap(self) -> None:
        cases = [((5, 5, 0.0, 2.0, 10.0), 5), ((5, 5, 0.0, 2.0, 8.0), 4), ((5, 1, 3.0, 2.0, 8.0), 1), ((1, 5, 0.0, 2.0, 8.0), 1), ((5, 5, 7.0, 2.0, 8.0), 0)]
        for args, want in cases:
            with self.subTest(args=args):
                self.assertEqual(run.batch_size(*args), want)

    def test_parse_transcript(self) -> None:
        lines = [
            json.dumps({"type": "system", "subtype": "init", "plugins": [{"name": "hr-plugin", "path": "/x"}]}),
            json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "hr-plugin:hr-risk"}}]}}),
            "not json",
            json.dumps({"type": "result", "result": "요약", "total_cost_usd": 1.5, "is_error": False}),
        ]
        result, plugins, skills = run.parse_transcript(lines)
        self.assertEqual(result["result"], "요약")
        self.assertEqual(plugins, ["hr-plugin"])
        self.assertEqual(skills, ["hr-plugin:hr-risk"])


if __name__ == "__main__":
    unittest.main()
