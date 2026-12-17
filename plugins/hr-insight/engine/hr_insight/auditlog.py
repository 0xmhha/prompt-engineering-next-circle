"""Tamper-evident append-only audit log for HR Insight (FR-49, FR-50, D26, D31)."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from hr_insight.canonical import canonical_sha256

DEFAULT_STATE_DIR: Path = Path.home() / ".local" / "state" / "hr-insight"
AUDIT_FILENAME: str = "audit.jsonl"

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class AuditLogError(RuntimeError):
    """Raised when audit log inputs are invalid or hash-chain verification fails."""


def resolve_audit_log_path(state_dir: str | Path | None = None) -> Path:
    """Resolve the audit.jsonl path under state_dir or the default user state directory."""
    base = DEFAULT_STATE_DIR if state_dir is None else Path(state_dir)
    return base / AUDIT_FILENAME


def verify_audit_log(state_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """Verify the entire SHA-256 hash chain of audit.jsonl and return all parsed entries."""
    log_path = resolve_audit_log_path(state_dir)
    if not log_path.exists():
        return []
    if not log_path.is_file():
        raise AuditLogError(f"Audit log path is not a regular file: {log_path}")

    raw_text = log_path.read_text(encoding="utf-8")
    if not raw_text:
        return []

    raw_lines = raw_text.splitlines()
    entries: list[dict[str, Any]] = []
    expected_prev = "GENESIS"

    for idx, line in enumerate(raw_lines, start=1):
        if not line.strip():
            raise AuditLogError(f"Blank line detected in audit log at line {idx}")
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise AuditLogError(f"Corrupt JSON in audit log at line {idx}: {exc}") from exc

        if not isinstance(obj, dict):
            raise AuditLogError(f"Audit log line {idx} is not a JSON object")

        prev_hash = obj.get("prev_hash")
        if prev_hash != expected_prev:
            raise AuditLogError(
                f"Audit hash chain broken at line {idx}: "
                f"expected prev_hash={expected_prev!r}, got {prev_hash!r}"
            )

        line_hash = obj.get("line_hash")
        if not isinstance(line_hash, str) or not _SHA256_HEX_RE.match(line_hash):
            raise AuditLogError(f"Malformed line_hash in audit log at line {idx}")

        payload_without_hash = {k: v for k, v in obj.items() if k != "line_hash"}
        computed_hash = canonical_sha256(payload_without_hash, strip_keys=frozenset())
        if computed_hash != line_hash:
            raise AuditLogError(
                f"line_hash mismatch in audit log at line {idx}: "
                f"stored {line_hash}, computed {computed_hash}"
            )

        entries.append(obj)
        expected_prev = line_hash

    return entries


def append_audit_entry(
    *,
    state_dir: str | Path | None = None,
    action: str,
    utc_time: str,
    os_user: str,
    purpose: str | None = None,
    input_hash: str | None = None,
    as_of_date: str | None = None,
    model_version: str | None = None,
    model_status: str | None = None,
    output_hashes: Mapping[str, str] | None = None,
    excluded_objector_count: int = 0,
    limit_warnings: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Append one hash-chained entry to audit.jsonl with 0600 permissions and fsync."""
    if not isinstance(action, str) or not action.strip():
        raise AuditLogError("action must be a non-empty string")
    if not isinstance(utc_time, str) or not utc_time.strip():
        raise AuditLogError("utc_time must be a non-empty string")
    if not isinstance(os_user, str) or not os_user.strip():
        raise AuditLogError("os_user must be a non-empty string")
    if isinstance(excluded_objector_count, bool) or not isinstance(excluded_objector_count, int):
        raise AuditLogError("excluded_objector_count must be an integer")
    if excluded_objector_count < 0:
        raise AuditLogError("excluded_objector_count must be non-negative")

    log_path = resolve_audit_log_path(state_dir)
    parent_dir = log_path.parent
    if not parent_dir.exists():
        parent_dir.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.chmod(parent_dir, 0o700)

    existing = verify_audit_log(state_dir)
    prev_hash = existing[-1]["line_hash"] if existing else "GENESIS"

    entry_payload: dict[str, Any] = {
        "action": action,
        "utc_time": utc_time,
        "os_user": os_user,
        "purpose": purpose,
        "input_hash": input_hash,
        "as_of_date": as_of_date,
        "model_version": model_version,
        "model_status": model_status,
        "output_hashes": {str(k): str(v) for k, v in output_hashes.items()} if output_hashes is not None else {},
        "excluded_objector_count": excluded_objector_count,
        "limit_warnings": [dict(w) for w in limit_warnings] if limit_warnings is not None else [],
        "prev_hash": prev_hash,
    }
    line_hash = canonical_sha256(entry_payload, strip_keys=frozenset())
    entry = {**entry_payload, "line_hash": line_hash}

    serialized = json.dumps(entry, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
    finally:
        if log_path.exists():
            os.chmod(log_path, 0o600)

    return entry
