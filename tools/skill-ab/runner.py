"""Layer 2: run the eval cases on one arm with `claude plugin eval`, then collect each run (skill-ab D-01).

Every run is a separate claude child with its own temporary home, config, and
working folder (verified in D-01). The command line always carries
--no-publish and an --output-dir outside the arm. With --keep-temp the eval
command keeps each run's folder sealed (mode 000, read-only); collect() opens it,
copies the trace, the final reply, and the files the run wrote (never a
`private` folder, a dot folder, or the case's own inputs), then deletes it.
"""

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

ALLOWED_TOOLS: Final = ("Bash", "Write", "Edit")


class RunnerError(Exception):
    """The eval command could not run or left no result."""


@dataclass
class RunRecord:
    case: str
    number: int
    passed: bool
    score: float
    cost_usd: float
    error: str | None
    graders: list[dict] = field(default_factory=list)


def eval_command(
    claude: str, arm_dir: Path, eval_dir: str, out_dir: Path, runs: int, case_glob: str | None,
    model: str | None, max_cost_usd: float | None,
) -> list[str]:  # fmt: skip
    command = [
        claude, "plugin", "eval", str(arm_dir), "--eval-dir", eval_dir, "--runs", str(runs),
        "--ablation", "none", "--no-publish", "--output-dir", str(out_dir), "--json", str(out_dir / "run.json"),
        "--report", str(out_dir / "report.html"), "--keep-temp", "--scaffold", "--trust-plugin",
    ]  # fmt: skip
    if case_glob:
        command += ["--case", case_glob]
    if model:
        command += ["--model", model]
    if max_cost_usd is not None:
        command += ["--max-cost-usd", str(max_cost_usd)]
    return [*command, "--allow-tools", *ALLOWED_TOOLS]


def run_arm(command: list[str], out_dir: Path) -> dict:
    """Run the eval command and return its JSON result. Exit 1 (a case under threshold) is normal here."""
    out_dir.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    (out_dir / "eval.log").write_text(done.stdout + "\n--- stderr ---\n" + done.stderr, encoding="utf-8")
    result_path = out_dir / "run.json"
    if not result_path.is_file():
        raise RunnerError(f"eval exited {done.returncode} without {result_path.name}; see {out_dir / 'eval.log'}")
    return json.loads(result_path.read_text(encoding="utf-8"))


def input_files(case_dir: Path) -> set[str]:
    """The files the case's prompt says the run starts with (they are inputs, not outputs)."""
    prompt = case_dir / "prompt.md"
    if not prompt.is_file():
        return set()
    match = re.search(r"^Input files: (.+)$", prompt.read_text(encoding="utf-8"), re.MULTILINE)
    return {name.strip() for name in match.group(1).split(",")} if match else set()


def _open_up(path: Path) -> None:
    """Give the owner rwx on a kept folder tree so it can be read and removed."""
    for folder in [path, *(p for p in path.rglob("*") if p.is_dir() and not p.is_symlink())] if path.exists() else []:
        try:
            folder.chmod(folder.stat().st_mode | stat.S_IRWXU)
        except PermissionError:
            pass


def _final_reply(trace: Path) -> str:
    reply = ""
    for line in trace.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "result" and isinstance(event.get("result"), str):
            reply = event["result"]
    return reply


def collect(run: dict, case_dir: Path, into: Path) -> None:
    """Copy one run's trace, reply, and outputs into `into`, then delete the kept folder."""
    into.mkdir(parents=True, exist_ok=True)
    trace_path = run.get("tracePath")
    if not trace_path:
        return
    kept = Path(trace_path).parents[1]
    if not re.fullmatch(r"e-[A-Za-z0-9]+", kept.name):
        raise RunnerError(f"Unexpected kept folder {kept}; not removing it")
    for folder in (kept, kept / "sealed"):
        if folder.exists():
            os.chmod(folder, 0o700)
    _open_up(kept)
    trace = Path(trace_path)
    if trace.is_file():
        shutil.copyfile(trace, into / "trace.jsonl")
        (into / "reply.md").write_text(_final_reply(trace), encoding="utf-8")
    cwd = kept / "sealed" / "home" / "cwd"
    skip = input_files(case_dir)
    if cwd.is_dir():
        for path in sorted(cwd.rglob("*")):
            rel = path.relative_to(cwd)
            if not path.is_file() or path.is_symlink() or rel.as_posix() in skip:
                continue
            if any(part == "private" or part.startswith(".") for part in rel.parts):
                continue
            target = into / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    shutil.rmtree(kept, ignore_errors=True)


def records(result: dict) -> list[RunRecord]:
    out = []
    for case in result.get("cases", []):
        for number, run in enumerate(case.get("arms", {}).get("with", []), start=1):
            out.append(
                RunRecord(
                    case=case["name"], number=number, passed=bool(run.get("passed")), score=float(run.get("score") or 0),
                    cost_usd=float(run.get("costUsd") or 0) + float(run.get("judgeCostUsd") or 0), error=run.get("error"),
                    graders=[{"name": g.get("name"), "passed": g.get("passed")} for g in run.get("graders", [])],
                )
            )  # fmt: skip
    return out


def collect_all(result: dict, arm_dir: Path, runs_dir: Path, arm_id: str) -> None:
    """Collect every run of one arm into runs/<case>/<arm id>/r<N>/."""
    for case in result.get("cases", []):
        case_dir = arm_dir / case.get("dir", "")
        for number, run in enumerate(case.get("arms", {}).get("with", []), start=1):
            collect(run, case_dir, runs_dir / case["name"] / arm_id / f"r{number}")
