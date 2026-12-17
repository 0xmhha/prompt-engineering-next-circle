"""TDD tests for append-only audit log and runtime/token limits (FR-49, FR-50, D26, D31, NFR-5)."""

from __future__ import annotations

import ast
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = PLUGIN_ROOT / "engine"
LIMITS_PATH = PLUGIN_ROOT / "config" / "limits.json"
AUDITLOG_PY = ENGINE_DIR / "hr_insight" / "auditlog.py"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))


class TestAuditLog(unittest.TestCase):
    """Verify append-only hash-chained auditlog.py and 0600 permissions (FR-49, FR-50, D26, D31)."""

    def test_constants_and_path_resolution(self) -> None:
        from hr_insight.auditlog import (
            AUDIT_FILENAME,
            DEFAULT_STATE_DIR,
            resolve_audit_log_path,
        )

        self.assertEqual(AUDIT_FILENAME, "audit.jsonl")
        self.assertEqual(DEFAULT_STATE_DIR, Path.home() / ".local" / "state" / "hr-insight")
        self.assertEqual(resolve_audit_log_path(), DEFAULT_STATE_DIR / "audit.jsonl")

        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(resolve_audit_log_path(tmp), Path(tmp) / "audit.jsonl")

    def test_no_delete_or_truncate_api_exists(self) -> None:
        import hr_insight.auditlog as auditlog

        forbidden_verbs = ("delete", "truncate", "remove", "clear", "purge", "reset")
        for attr in dir(auditlog):
            lower = attr.lower()
            self.assertFalse(
                any(verb in lower for verb in forbidden_verbs),
                msg=f"auditlog.py must not expose delete/truncate symbol: {attr}",
            )

        tree = ast.parse(AUDITLOG_PY.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                lower = node.name.lower()
                self.assertFalse(
                    any(verb in lower for verb in forbidden_verbs),
                    msg=f"auditlog.py must not define delete/truncate function: {node.name}",
                )

    def test_append_creates_0600_file_and_verifies_hash_chain(self) -> None:
        from hr_insight.auditlog import (
            AuditLogError,
            append_audit_entry,
            resolve_audit_log_path,
            verify_audit_log,
        )

        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "new_state_dir"
            self.assertEqual(verify_audit_log(state_dir), [])

            entry1 = append_audit_entry(
                state_dir=state_dir,
                action="build",
                utc_time="2026-12-08T12:00:00Z",
                os_user="hr_admin",
                purpose="organization summary",
                input_hash="a" * 64,
                as_of_date="2026-04-30",
                model_version="scorecard-v1",
                model_status="passed",
                output_hashes={"safe_summary": "b" * 64},
                excluded_objector_count=2,
                limit_warnings=[],
            )
            log_path = resolve_audit_log_path(state_dir)
            self.assertTrue(log_path.is_file())
            self.assertEqual(stat.S_IMODE(state_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(log_path.stat().st_mode), 0o600)
            self.assertEqual(entry1["prev_hash"], "GENESIS")
            self.assertEqual(entry1["excluded_objector_count"], 2)
            self.assertEqual(len(entry1["line_hash"]), 64)

            entry2 = append_audit_entry(
                state_dir=state_dir,
                action="hr-file",
                utc_time="2026-12-08T12:05:00Z",
                os_user="hr_admin",
                purpose="1on1 supportive check-in planning",
                input_hash="a" * 64,
                as_of_date="2026-04-30",
                model_version="scorecard-v1",
                model_status="passed",
                output_hashes={"hr_html": "c" * 64},
                excluded_objector_count=2,
            )
            self.assertEqual(entry2["prev_hash"], entry1["line_hash"])

            entries = verify_audit_log(state_dir)
            self.assertEqual(len(entries), 2)
            self.assertEqual(entries[0]["line_hash"], entry1["line_hash"])
            self.assertEqual(entries[1]["line_hash"], entry2["line_hash"])

            # Detect any field edit (tampering)
            raw_lines = log_path.read_text(encoding="utf-8").splitlines()
            tampered_obj = json.loads(raw_lines[0])
            tampered_obj["excluded_objector_count"] = 0
            log_path.write_text(
                "\n".join([json.dumps(tampered_obj), raw_lines[1]]) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(AuditLogError):
                verify_audit_log(state_dir)

            # Appending onto a tampered chain must also fail
            with self.assertRaises(AuditLogError):
                append_audit_entry(
                    state_dir=state_dir,
                    action="render-org",
                    utc_time="2026-12-08T12:10:00Z",
                    os_user="hr_admin",
                )

            # Deleting line 1 leaves line 2 whose prev_hash != GENESIS -> fails
            log_path.write_text(raw_lines[1] + "\n", encoding="utf-8")
            with self.assertRaises(AuditLogError):
                verify_audit_log(state_dir)

            # Corrupt JSON fails
            log_path.write_text("{not-json\n", encoding="utf-8")
            with self.assertRaises(AuditLogError):
                verify_audit_log(state_dir)

    def test_append_audit_entry_validates_inputs(self) -> None:
        from hr_insight.auditlog import AuditLogError, append_audit_entry

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(AuditLogError):
                append_audit_entry(
                    state_dir=tmp,
                    action="",
                    utc_time="2026-12-08T12:00:00Z",
                    os_user="hr_admin",
                )
            with self.assertRaises(AuditLogError):
                append_audit_entry(
                    state_dir=tmp,
                    action="build",
                    utc_time="2026-12-08T12:00:00Z",
                    os_user="hr_admin",
                    excluded_objector_count=-1,
                )


class TestLimitsAndAcceptance5(unittest.TestCase):
    """Verify limits.py loading, strict exceedance checks, and Acceptance 5 audit logging."""

    def test_shipped_limits_json_schema(self) -> None:
        from hr_insight.limits import load_limits

        self.assertTrue(LIMITS_PATH.is_file(), f"Missing {LIMITS_PATH}")
        cfg = load_limits(LIMITS_PATH)
        self.assertIsInstance(cfg["frozen"], bool)
        self.assertEqual(cfg["multiplier"], 1.5)
        for subcmd in ("inspect", "map", "build", "render_org", "audit_html", "full_workflow"):
            self.assertIn(subcmd, cfg["wall_clock_seconds"])
        for tkey in ("input_tokens", "output_tokens", "total_tokens"):
            self.assertIn(tkey, cfg["tokens"])

    def test_check_limits_exact_boundary_passes_and_over_limit_warns(self) -> None:
        from hr_insight.limits import check_limits, load_limits

        cfg = load_limits(LIMITS_PATH)

        # Exactly equal to limits must NOT emit warnings (strictly greater only)
        ok_warnings = check_limits(
            limits_config=cfg,
            subcommand="render-org",
            elapsed_seconds=float(cfg["wall_clock_seconds"]["render_org"]),
            input_tokens=int(cfg["tokens"]["input_tokens"]),
            output_tokens=int(cfg["tokens"]["output_tokens"]),
            total_tokens=int(cfg["tokens"]["total_tokens"]),
        )
        self.assertEqual(ok_warnings, [])

        # Exceeding wall clock and all token counts emits structured warnings
        over_warnings = check_limits(
            limits_config=cfg,
            subcommand="render-org",
            elapsed_seconds=float(cfg["wall_clock_seconds"]["render_org"]) + 0.5,
            input_tokens=int(cfg["tokens"]["input_tokens"]) + 1,
            output_tokens=int(cfg["tokens"]["output_tokens"]) + 10,
            total_tokens=int(cfg["tokens"]["total_tokens"]) + 11,
        )
        metrics = {w["metric"]: w for w in over_warnings}
        self.assertEqual(
            set(metrics.keys()),
            {"wall_clock_seconds", "input_tokens", "output_tokens", "total_tokens"},
        )
        for metric_name, w in metrics.items():
            self.assertEqual(w["subcommand"], "render-org")
            self.assertGreater(w["observed"], w["limit"])
            self.assertIn(metric_name, w["message"])

    def test_forced_over_limit_writes_warning_into_audit_log_acceptance_5(self) -> None:
        from hr_insight.auditlog import AuditLogError, append_audit_entry, resolve_audit_log_path, verify_audit_log
        from hr_insight.limits import check_limits, load_limits

        cfg = load_limits(LIMITS_PATH)
        warnings = check_limits(
            limits_config=cfg,
            subcommand="build",
            elapsed_seconds=float(cfg["wall_clock_seconds"]["build"]) + 12.5,
            input_tokens=int(cfg["tokens"]["input_tokens"]) + 500,
        )
        self.assertEqual(len(warnings), 2)

        with tempfile.TemporaryDirectory() as tmp:
            entry = append_audit_entry(
                state_dir=tmp,
                action="build",
                utc_time="2026-12-08T12:30:00Z",
                os_user="hr_admin",
                purpose="acceptance-5 forced limit test",
                input_hash="d" * 64,
                as_of_date="2026-04-30",
                model_version="scorecard-v1",
                model_status="passed",
                output_hashes={"safe_summary": "e" * 64},
                excluded_objector_count=0,
                limit_warnings=warnings,
            )
            self.assertEqual(len(entry["limit_warnings"]), 2)
            verified = verify_audit_log(tmp)
            self.assertEqual(len(verified), 1)
            self.assertEqual(verified[0]["limit_warnings"], warnings)

            # Tampering inside limit_warnings must also break line_hash!
            log_path = resolve_audit_log_path(tmp)
            tampered = json.loads(log_path.read_text(encoding="utf-8").splitlines()[0])
            tampered["limit_warnings"][0]["observed"] = 0.1
            log_path.write_text(json.dumps(tampered) + "\n", encoding="utf-8")
            with self.assertRaises(AuditLogError):
                verify_audit_log(tmp)


if __name__ == "__main__":
    unittest.main()
