"""skill-ab: compare two versions of a skill on the same eval cases.

Specs: docs/specs/skill-ab/ (decisions D-01 to D-05, requirements, design, plan).

Usage:
    python3 tools/skill-ab/skill_ab.py snapshot --plugin plugins/hr-plugin
    python3 tools/skill-ab/skill_ab.py run --plugin plugins/hr-plugin --skill analyze-hr-attrition-risk \
        --a 0.3.12_efc2ee85 [--b <snapshot id or dir>] --target monthly-run --runs 3 --dry-run
    python3 tools/skill-ab/skill_ab.py reveal --experiment <experiment folder> --votes ~/Downloads/votes.csv
    python3 tools/skill-ab/skill_ab.py list --plugin hr-plugin
"""

import sys

# The tool must never leave __pycache__/ beside its modules or a plugin's.
sys.dont_write_bytecode = True

import argparse  # noqa: E402
from pathlib import Path  # noqa: E402

import blind  # noqa: E402
import compare  # noqa: E402
import experiment  # noqa: E402
import runner  # noqa: E402
import snapshots  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE = REPO.parent / ".workspace"


def _snapshot(args: argparse.Namespace) -> int:
    snap = snapshots.take(args.plugin, args.workspace)
    print(f"Snapshot: {snap.id}")
    print(f"Folder: {snap.path}")
    return 0


def _run(args: argparse.Namespace) -> int:
    trusted = (experiment.REPO, *(args.trust_source or []))
    plan = experiment.plan(
        args.plugin, args.skill, args.a, args.b, args.workspace, args.runs, args.case, args.target or [], args.model,
        trusted,
    )
    print(plan.text())
    if args.dry_run:
        print("Dry run: nothing was run.")
        return 0
    folder = experiment.execute(plan, args.workspace, args.max_cost_usd, args.claude)
    print(f"Experiment: {folder}")
    print((folder / "verdict.md").read_text(encoding="utf-8"))
    return 0


def _reveal(args: argparse.Namespace) -> int:
    result = blind.reveal(args.experiment, args.votes)
    print(f"{result['votes']} votes on {result['pairs']} pairs")
    for case, c in result["cases"].items():
        print(f"{case}: A {c['A']}, B {c['B']}, tie {c['tie']}, not voted {c['pairs'] - c['A'] - c['B'] - c['tie']}")
    print(f"Added to {args.experiment / 'verdict.md'}")
    return 0


def _list(args: argparse.Namespace) -> int:
    root = args.workspace / args.plugin
    indexes = sorted(root.glob(f"{args.skill or '*'}/ab/INDEX.md"))
    if not indexes:
        print(f"No experiments under {root}")
        return 0
    for index in indexes:
        print(f"## {index.parent.parent.name}\n")
        print(index.read_text(encoding="utf-8"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="skill_ab.py", description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=Path, default=DEFAULT_WORKSPACE, help="default: ../.workspace")
    commands = parser.add_subparsers(dest="command", required=True)
    snap = commands.add_parser("snapshot", help="freeze a plugin folder as a hash-named copy")
    snap.add_argument("--plugin", type=Path, required=True)
    snap.set_defaults(handler=_snapshot)

    run = commands.add_parser("run", help="run one A/B experiment for one skill")
    run.add_argument("--plugin", type=Path, required=True, help="plugin folder; B defaults to its current content")
    run.add_argument("--skill", required=True, help="skill folder name; cases come from evals/<skill>/")
    run.add_argument("--a", required=True, help="snapshot id or plugin folder for A (before the change)")
    run.add_argument("--b", help="snapshot id or plugin folder for B (default: --plugin as it is now)")
    run.add_argument("--case", help="glob of case names (default: all)")
    run.add_argument("--target", action="append", help="case the change is meant to fix; repeat for more")
    run.add_argument("--runs", type=int, default=3, help="runs per case and arm (default 3, handbook minimum)")
    run.add_argument("--model")
    run.add_argument("--max-cost-usd", type=float, help="passed to claude plugin eval for each arm")
    run.add_argument("--dry-run", action="store_true", help="print the plan and the run count, run nothing")
    run.add_argument("--trust-source", type=Path, action="append",
                     help="also run plugins snapshotted from this folder (default: this repository only)")  # fmt: skip
    run.add_argument("--claude", default="claude", help=argparse.SUPPRESS)
    run.set_defaults(handler=_run)

    rev = commands.add_parser("reveal", help="map blind votes back to A and B")
    rev.add_argument("--experiment", type=Path, required=True, help="experiment folder")
    rev.add_argument("--votes", type=Path, required=True, help="votes.csv exported from blind.html")
    rev.set_defaults(handler=_reveal)

    lst = commands.add_parser("list", help="print the experiment index")
    lst.add_argument("--plugin", required=True, help="plugin name")
    lst.add_argument("--skill")
    lst.set_defaults(handler=_list)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (
        snapshots.SnapshotError, compare.CompareError, runner.RunnerError, experiment.ExperimentError,
        blind.BlindError,
    ) as error:  # fmt: skip
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
