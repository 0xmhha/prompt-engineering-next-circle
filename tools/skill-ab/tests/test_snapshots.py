"""Tests for snapshots.py (skill-ab D-02).

Run from tools/skill-ab: python3 -B -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL))

import snapshots  # noqa: E402
import skill_ab  # noqa: E402


def make_plugin(root: Path, version: str = "0.1.0", body: str = "hello") -> Path:
    plugin = root / "src" / "demo"
    (plugin / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "demo", "version": version}))
    (plugin / "skills" / "s").mkdir(parents=True, exist_ok=True)
    (plugin / "skills" / "s" / "SKILL.md").write_text(body)
    return plugin


class SnapshotTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.ws = self.root / "ws"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_same_content_maps_to_one_snapshot(self) -> None:
        plugin = make_plugin(self.root)
        first = snapshots.take(plugin, self.ws)
        second = snapshots.take(plugin, self.ws)
        self.assertEqual(first.id, second.id)
        self.assertTrue(first.id.startswith("0.1.0_"))
        self.assertEqual(len(list((self.ws / "demo" / "_snapshots").iterdir())), 1)
        self.assertEqual((first.plugin_dir / "skills" / "s" / "SKILL.md").read_text(), "hello")

    def test_one_byte_change_makes_a_new_snapshot(self) -> None:
        plugin = make_plugin(self.root)
        first = snapshots.take(plugin, self.ws)
        (plugin / "skills" / "s" / "SKILL.md").write_text("hellO")
        self.assertNotEqual(first.id, snapshots.take(plugin, self.ws).id)

    def test_bytecode_ds_store_and_eval_results_are_skipped(self) -> None:
        plugin = make_plugin(self.root)
        before = snapshots.take(plugin, self.ws).id
        for rel in ("skills/s/__pycache__/x.pyc", "skills/.DS_Store", "evals/s/results/2026/aggregate-result.json"):
            (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
            (plugin / rel).write_text("noise")
        snap = snapshots.take(plugin, self.ws)
        self.assertEqual(snap.id, before)
        self.assertFalse((snap.plugin_dir / "evals").exists())

    def test_metadata_is_recorded_beside_the_copy(self) -> None:
        snap = snapshots.take(make_plugin(self.root), self.ws)
        meta = json.loads((snap.path / snapshots.META_FILE).read_text())
        for key in ("id", "plugin", "version", "content_hash", "git_head", "uncommitted_changes", "taken_at", "source"):
            self.assertIn(key, meta)
        self.assertFalse((snap.plugin_dir / snapshots.META_FILE).exists())

    def test_a_changed_snapshot_is_refused(self) -> None:
        snap = snapshots.take(make_plugin(self.root), self.ws)
        (snap.plugin_dir / "skills" / "s" / "SKILL.md").write_text("edited later")
        with self.assertRaises(snapshots.SnapshotError):
            snapshots.load(snap.path)

    def test_resolve_takes_an_id_or_a_folder(self) -> None:
        plugin = make_plugin(self.root)
        snap = snapshots.resolve(str(plugin), "demo", self.ws)
        self.assertEqual(snapshots.resolve(snap.id, "demo", self.ws).id, snap.id)
        with self.assertRaises(snapshots.SnapshotError):
            snapshots.resolve("0.9.9_deadbeef", "demo", self.ws)

    def test_workspace_inside_a_plugin_is_refused(self) -> None:
        plugin = make_plugin(self.root)
        with self.assertRaises(snapshots.SnapshotError):
            snapshots.take(plugin, plugin / "ws")

    def test_cli_prints_the_id_and_exits_2_on_errors(self) -> None:
        plugin = make_plugin(self.root)
        self.assertEqual(skill_ab.main(["--workspace", str(self.ws), "snapshot", "--plugin", str(plugin)]), 0)
        self.assertEqual(skill_ab.main(["--workspace", str(self.ws), "snapshot", "--plugin", str(self.root)]), 2)


if __name__ == "__main__":
    unittest.main()
