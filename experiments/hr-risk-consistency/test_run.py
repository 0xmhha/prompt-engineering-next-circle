"""Tests for run.py's command line and transcript parsing."""

from __future__ import annotations

import json
import unittest

import run


class RunTest(unittest.TestCase):
    def test_command_isolates_settings_and_caps_cost(self) -> None:
        command = run.build_command("claude", "claude-opus-5-5", "prompt", 4.0)
        self.assertEqual(command[command.index("--setting-sources") + 1], "project")
        self.assertEqual(command[command.index("--max-budget-usd") + 1], "4.00")
        self.assertIn("Skill", command)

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
