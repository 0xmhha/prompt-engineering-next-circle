"""Run the hr-risk skill headless N times and check each run against the answer key.

Each run is one `claude -p` child started in its own empty temporary folder; its
outputs are then moved to <run>/out/. The child loads the plugin from the
repository with --plugin-dir and only project settings, so the user's installed
copy of the plugin, hooks and permission lists do not leak in.

The temporary folder must be outside the home folder. Below it, the search for
project instructions in parent folders reaches ~/.claude/CLAUDE.md, and the
user's personal answer rules change the summary. CLAUDE* environment variables
of the calling session are dropped for the same reason.

Runs share no conversation, so --parallel N starts N of them at once. They do
share /tmp, where a run may leave scripts that another run could pick up.

Cost control (decision 10): every run gets --max-budget-usd, and the set only
starts as many runs as fit under the set cap if each used its whole budget.
When the cap stops a set, the script exits with status 2 so a person decides
what happens next.

The fixture is synthetic. Running this sends it to the model API; do not point
it at real HR data.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path

import compare

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
PLUGIN_DIR = REPO_ROOT / "plugins" / "hr-plugin-pure"
DEFAULT_SETS_DIR = REPO_ROOT.parent / ".workspace" / "hr-plugin" / "hr-risk" / "consistency"
# The documented way to start the skill. A request in plain words makes the model
# open the workbook, names included, before it loads the skill.
PROMPT_TEMPLATE = compare.DIRECT_CALL_PREFIX + " {fixture}"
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


def isolated_workdir() -> Path:
    """Create an empty folder outside the home folder."""
    folder = Path(tempfile.mkdtemp(prefix="hr-risk-run-")).resolve()
    if folder.is_relative_to(Path.home().resolve()):
        folder.rmdir()
        raise SystemExit(f"temporary folder {folder} is under the home folder; set TMPDIR to a folder outside it")
    return folder


def child_env() -> dict[str, str]:
    """Return the environment without the calling session's CLAUDE* variables."""
    return {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}


def run_once(run_dir: Path, claude: str, model: str, prompt: str, budget: float) -> RunMeta:
    """Run the skill once in run_dir and save transcript, summary and meta."""
    run_dir.mkdir(parents=True)
    command = build_command(claude, model, prompt, budget)
    (run_dir / compare.COMMAND_FILE).write_text(json.dumps(command, ensure_ascii=False, indent=2), encoding="utf-8")
    workdir = isolated_workdir()
    started = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    try:
        done = subprocess.run(command, cwd=workdir, env=child_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=RUN_TIMEOUT_SECONDS, check=False)
        stdout, stderr, code = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as err:
        stdout = err.stdout.decode() if isinstance(err.stdout, bytes) else (err.stdout or "")
        stderr, code = f"timeout after {RUN_TIMEOUT_SECONDS}s", -1
    for item in workdir.iterdir():
        shutil.move(item, run_dir / item.name)
    workdir.rmdir()
    (run_dir / compare.TRANSCRIPT_FILE).write_text(stdout, encoding="utf-8")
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


def batch_size(parallel: int, remaining: int, spent: float, run_budget: float, set_cap: float) -> int:
    """Return how many runs may start now without any chance of passing the set cap."""
    affordable = int((set_cap - spent) / run_budget + 1e-9)
    return max(0, min(parallel, remaining, affordable))


def main(argv: Sequence[str] | None = None) -> int:
    """Run one set of N runs, stopping at the cost cap, then write the set report."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", required=True, help="set name, e.g. 20261218-opus-dry")
    parser.add_argument("--model", required=True)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=1, help="how many runs to start at once")
    parser.add_argument("--run-budget-usd", type=float, default=DEFAULT_RUN_BUDGET_USD)
    parser.add_argument("--set-cap-usd", type=float, default=DEFAULT_SET_CAP_USD)
    parser.add_argument("--fixture", type=Path, default=compare.DEFAULT_FIXTURE)
    parser.add_argument("--sets-dir", type=Path, default=DEFAULT_SETS_DIR)
    parser.add_argument("--claude", default=shutil.which("claude") or "claude")
    args = parser.parse_args(argv)
    if args.parallel < 1 or args.run_budget_usd <= 0:
        parser.error("--parallel must be at least 1 and --run-budget-usd above 0")

    set_dir = args.sets_dir / args.set
    if set_dir.exists():
        raise SystemExit(f"set already exists: {set_dir}")
    prompt = PROMPT_TEMPLATE.format(fixture=args.fixture.resolve())
    spent = 0.0
    stopped = False
    done = 0
    while done < args.runs:
        size = batch_size(args.parallel, args.runs - done, spent, args.run_budget_usd, args.set_cap_usd)
        if size == 0:
            stopped = True
            break
        run_dirs = [set_dir / f"run-{number}" for number in range(done + 1, done + size + 1)]
        with ThreadPoolExecutor(size) as pool:
            for meta in pool.map(lambda d: run_once(d, args.claude, args.model, prompt, args.run_budget_usd), run_dirs):
                spent += meta.cost_usd
                sys.stdout.write(json.dumps({**asdict(meta), "set_spent_usd": round(spent, 4)}, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        done += size
    report = compare.check_set(set_dir, compare.DEFAULT_REFERENCE, args.fixture)
    sys.stdout.write(compare.render_markdown(report))
    (set_dir / "set_cost.json").write_text(json.dumps({"spent_usd": round(spent, 4), "stopped_at_cap": stopped}, indent=2), encoding="utf-8")
    if stopped:
        sys.stdout.write(f"stopped: next run could pass the set cap ${args.set_cap_usd:.2f} (spent ${spent:.2f})\n")
        return EXIT_CAP_REACHED
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
