"""Decide whether a Bash call may touch HR data. Called by guard-data.sh.

Reads the PreToolUse hook input on stdin. Prints a deny decision when
  - an hr-plugin subagent's command, or a script it runs from outside the plugin,
    names the hr-risk-private folder, or a .xlsx path that points to an existing
    file outside out/hr-plugin/, or
  - any command runs `git add` or `git commit` with a .xlsx file.
Prints nothing otherwise, which lets the call go ahead.

A .xlsx name that is not an existing file (a file name quoted in a report, a
path still to be written) is let through, so only reads of real workbooks stop.
This stops mistakes, not deliberate evasion: a path built inside code is not seen.
Standard library only.
"""

from __future__ import annotations

import glob
import json
import os
import re
import shlex
import sys
from collections.abc import Iterable
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
AGENT_PREFIX = "hr-plugin:"
PRIVATE_PART = "hr-risk-private"
ALLOWED_XLSX_PART = "out/hr-plugin/"
SCRIPT_SUFFIXES = (".py", ".sh")
MAX_SCRIPT_BYTES = 1_000_000
QUOTED_XLSX_RE = re.compile(r"""(['"])([^'"\n]*?\.xlsx)\1""", re.I)
BARE_XLSX_RE = re.compile(r"""[^\s'"`;|&<>()=,]+\.xlsx\b""", re.I)
GLOB_CHARS = frozenset("*?[")
GIT_STORE_RE = re.compile(r"(?:^|[;&|(]|\bthen\b|\bdo\b)\s*git\s+(?:-C\s+\S+\s+)?(?:add|commit)\b[^;&|\n]*\.xlsx", re.M)
GIT_MESSAGE_RE = re.compile(r"""(?:\s-m|\s--message)(?:=|\s+)(?:"(?:[^"\\]|\\.)*"|'[^']*'|\S+)""")
REASON_PRIVATE ="hr-plugin 서브에이전트는 대응표와 키가 있는 hr-risk-private 폴더를 열지 않습니다."
REASON_SOURCE = "hr-plugin 서브에이전트는 브리프에 적힌 out/hr-plugin/ 안의 파일만 읽습니다. 원본 엑셀은 열지 않습니다."
REASON_GIT = "데이터 엑셀(.xlsx)은 저장소에 올리지 않습니다."


def xlsx_names(text: str) -> set[str]:
    names = {m.group(2) for m in QUOTED_XLSX_RE.finditer(text)}
    return names | {m.group(0) for m in BARE_XLSX_RE.finditer(text)}


def existing_files(name: str, cwd: Path) -> list[Path]:
    """The files a name points to from cwd, with ~ and glob patterns expanded."""
    pattern = os.path.expanduser(name)
    if not os.path.isabs(pattern):
        pattern = str(cwd / pattern)
    candidates = glob.glob(pattern) if GLOB_CHARS & set(pattern) else [pattern]
    found: list[Path] = []
    for candidate in candidates:
        path = Path(candidate)
        try:
            if path.is_file():
                found.append(path.resolve())
        except OSError:
            continue
    return found


def problem(text: str, cwd: Path) -> str | None:
    if PRIVATE_PART in text:
        return REASON_PRIVATE
    for name in xlsx_names(text):
        if any(ALLOWED_XLSX_PART not in path.as_posix() for path in existing_files(name, cwd)):
            return REASON_SOURCE
    return None


def scripts_run(command: str, cwd: Path) -> Iterable[Path]:
    """Script files named in the command, outside the plugin, that exist."""
    try:
        words = shlex.split(command, comments=False, posix=True)
    except ValueError:
        words = command.split()
    for word in words:
        if not word.endswith(SCRIPT_SUFFIXES):
            continue
        path = Path(word) if Path(word).is_absolute() else cwd / word
        try:
            path = path.resolve()
        except OSError:
            continue
        if path.is_file() and PLUGIN_ROOT not in path.parents:
            yield path


def decide(event: dict) -> str | None:
    command = str(event.get("tool_input", {}).get("command", ""))
    # A commit message may mention a workbook without adding one.
    if GIT_STORE_RE.search(GIT_MESSAGE_RE.sub(" ", command)):
        return REASON_GIT
    if not str(event.get("agent_type", "")).startswith(AGENT_PREFIX):
        return None
    cwd = Path(str(event.get("cwd") or "."))
    found = problem(command, cwd)
    if found:
        return found
    for script in scripts_run(command, cwd):
        try:
            if script.stat().st_size > MAX_SCRIPT_BYTES:
                continue
            found = problem(script.read_text(encoding="utf-8", errors="ignore"), cwd)
        except OSError:
            continue
        if found:
            return found
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    reason = decide(event) if isinstance(event, dict) else None
    if reason:
        json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}, sys.stdout, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
