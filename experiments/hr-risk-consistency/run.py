"""Run the hr-risk skill headless N times and check each run against the answer key.

Each run is one `claude -p` child started in its own empty run directory, so
the skill's outputs land in <run>/out/. The child loads the plugin from the
repository with --plugin-dir and only project settings, so the user's installed
copy of the plugin, hooks and permission lists do not leak in.

Cost control (decision 10): every run gets --max-budget-usd, and the set stops
before a run that could push the total past the set cap. When the cap stops a
set, the script exits with status 2 so a person decides what happens next.

The fixture is synthetic. Running this sends it to the model API; do not point
it at real HR data.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import compare

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
PLUGIN_DIR = REPO_ROOT / "plugins" / "hr-plugin-pure"
DEFAULT_SETS_DIR = REPO_ROOT.parent / ".workspace" / "hr-plugin" / "hr-risk" / "consistency"
PROMPT_TEMPLATE = "{fixture} 이 인사 데이터로 이번 달 퇴직 위험 분석해줘."
ALLOWED_TOOLS: tuple[str, ...] = ("Skill", "Bash", "Read", "Write", "Edit", "Glob", "Grep")
DEFAULT_RUN_BUDGET_USD = 4.0
DEFAULT_SET_CAP_USD = 20.0
RUN_TIMEOUT_SECONDS = 3600
EXIT_CAP_REACHED = 2


@dataclass(frozen=True, slots=True)
class RunMeta:
    """What one run cost and how it ended."""

    run: str
    model: str
    started_at: str
    exit_code: int
    is_error: bool
    cost_usd: float
    duration_ms: int
    num_turns: int
    plugins: list[str]
    skills_invoked: list[str]


def build_command(claude: str, model: str, prompt: str, budget: float) -> list[str]:
    """Return the headless command for one run."""
    return [
        claude, "-p", prompt,
        "--model", model,
        "--plugin-dir", str(PLUGIN_DIR),
        "--setting-sources", "project",
        "--permission-mode", "dontAsk",
        "--allowedTools", *ALLOWED_TOOLS,
        "--output-format", "stream-json", "--verbose",
        "--max-budget-usd", f"{budget:.2f}",
        "--no-session-persistence",
    ]  # fmt: skip


def parse_transcript(lines: Sequence[str]) -> tuple[dict[str, object], list[str], list[str]]:
    """Return the final result event, the plugins loaded and the skills invoked."""
    result: dict[str, object] = {}
    plugins: list[str] = []
    skills: list[str] = []
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            plugins = [str(p.get("name", p)) if isinstance(p, dict) else str(p) for p in event.get("plugins", [])]
        elif event.get("type") == "assistant":
            for block in event.get("message", {}).get("content", []):
                if block.get("type") == "tool_use" and block.get("name") == "Skill":
                    skills.append(str(block.get("input", {}).get("skill")))
        elif event.get("type") == "result":
            result = event
    return result, plugins, skills


def run_once(run_dir: Path, claude: str, model: str, prompt: str, budget: float) -> RunMeta:
    """Run the skill once in run_dir and save transcript, summary and meta."""
    run_dir.mkdir(parents=True)
    command = build_command(claude, model, prompt, budget)
    (run_dir / "command.json").write_text(json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8")
    started = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    try:
        done = subprocess.run(command, cwd=run_dir, capture_output=True, text=True, timeout=RUN_TIMEOUT_SECONDS, check=False)
        stdout, stderr, code = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as err:
        stdout = err.stdout.decode() if isinstance(err.stdout, bytes) else (err.stdout or "")
        stderr, code = f"timeout after {RUN_TIMEOUT_SECONDS}s", -1
    (run_dir / "transcript.jsonl").write_text(stdout, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
    result, plugins, skills = parse_transcript(stdout.splitlines())
    (run_dir / compare.SUMMARY_FILE).write_text(str(result.get("result", "")), encoding="utf-8")
    meta = RunMeta(
        run=run_dir.name,
        model=model,
        started_at=started,
        exit_code=code,
        is_error=bool(result.get("is_error", True)),
        cost_usd=float(result.get("total_cost_usd", 0.0) or 0.0),  # type: ignore[arg-type]
        duration_ms=int(result.get("duration_ms", 0) or 0),  # type: ignore[arg-type]
        num_turns=int(result.get("num_turns", 0) or 0),  # type: ignore[arg-type]
        plugins=plugins,
        skills_invoked=skills,
    )
    (run_dir / "meta.json").write_text(json.dumps(asdict(meta), ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main(argv: Sequence[str] | None = None) -> int:
    """Run one set of N runs, stopping at the cost cap, then write the set report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", required=True, help="set name, e.g. 20261218-opus-dry")
    parser.add_argument("--model", required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--run-budget-usd", type=float, default=DEFAULT_RUN_BUDGET_USD)
    parser.add_argument("--set-cap-usd", type=float, default=DEFAULT_SET_CAP_USD)
    parser.add_argument("--fixture", type=Path, default=compare.DEFAULT_FIXTURE)
    parser.add_argument("--sets-dir", type=Path, default=DEFAULT_SETS_DIR)
    parser.add_argument("--claude", default=shutil.which("claude") or "claude")
    args = parser.parse_args(argv)

    set_dir = args.sets_dir / args.set
    if set_dir.exists():
        raise SystemExit(f"set already exists: {set_dir}")
    prompt = PROMPT_TEMPLATE.format(fixture=args.fixture.resolve())
    spent = 0.0
    stopped = False
    for number in range(1, args.runs + 1):
        if spent + args.run_budget_usd > args.set_cap_usd:
            stopped = True
            break
        meta = run_once(set_dir / f"run-{number}", args.claude, args.model, prompt, args.run_budget_usd)
        spent += meta.cost_usd
        sys.stdout.write(json.dumps({**asdict(meta), "set_spent_usd": round(spent, 4)}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    report = compare.check_set(set_dir, compare.DEFAULT_REFERENCE, args.fixture)
    sys.stdout.write(compare.render_markdown(report))
    (set_dir / "set_cost.json").write_text(json.dumps({"spent_usd": round(spent, 4), "stopped_at_cap": stopped}, indent=2), encoding="utf-8")
    if stopped:
        sys.stdout.write(f"stopped: next run could pass the set cap ${args.set_cap_usd:.2f} (spent ${spent:.2f})\n")
        return EXIT_CAP_REACHED
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
