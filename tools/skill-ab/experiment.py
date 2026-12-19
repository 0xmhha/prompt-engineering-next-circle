"""The `run` command: one A/B experiment for one skill (skill-ab design).

Folder: <workspace>/<plugin>/<skill>/ab/<date>_<hashA8>_vs_<hashB8>[-r<N>]/
Only arms.json, meta.json, and verdict.md say which arm is A.
"""

import fnmatch
import hashlib
import json
import random
import re
import shutil
import string
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import blind
import compare
import runner
import snapshots
import verdict

TOOL = Path(__file__).resolve().parent
REPO = TOOL.parents[1]
SUITE_PARTS = ("evals/{skill}", "fixtures")


class ExperimentError(Exception):
    """The experiment cannot start."""


@dataclass
class Plan:
    plugin: str
    skill: str
    a: snapshots.Snapshot
    b: snapshots.Snapshot
    cases: list[str]
    targets: list[str]
    runs: int
    model: str | None
    target_file: Path | None
    case_glob: str | None = None

    @property
    def eval_runs(self) -> int:
        return len(self.cases) * self.runs * 2

    def text(self) -> str:
        lines = [
            f"Plugin: {self.plugin} | skill: {self.skill}",
            f"A: {self.a.id} | B: {self.b.id}",
            f"Cases ({len(self.cases)}): {', '.join(self.cases)}",
            f"Targets: {', '.join(self.targets) or 'none'}",
            f"Runs per case and arm: {self.runs} | model: {self.model or 'default'}",
            f"Eval runs to make: {self.eval_runs} (each is a claude session billed to you)",
            f"Layer 1: {self.target_file.name if self.target_file else 'no target file, skipped'}",
        ]
        return "\n".join(lines)


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for rel in snapshots.files_of(root) if root.is_dir() else []:
        digest.update(rel.as_posix().encode() + b"\0" + (root / rel).read_bytes())
    return digest.hexdigest()


def _check_source(snap: snapshots.Snapshot, allowed_roots: tuple[Path, ...]) -> None:
    """--scaffold and --trust-plugin run the plugin's own code: only for plugins from trusted folders
    (this repository, plus folders named with --trust-source)."""
    meta = json.loads((snap.path / snapshots.META_FILE).read_text(encoding="utf-8"))
    source = Path(meta["source"]).resolve()
    if not any(root.resolve() in (source, *source.parents) for root in allowed_roots):
        roots = ", ".join(str(r) for r in allowed_roots)
        raise ExperimentError(f"Snapshot {snap.id} came from {source}, outside the trusted folders ({roots})")


def plan(
    plugin_dir: Path, skill: str, a_ref: str, b_ref: str | None, workspace: Path, runs: int,
    case_glob: str | None, targets: list[str], model: str | None, allowed_roots: tuple[Path, ...] = (REPO,),
) -> Plan:  # fmt: skip
    name = snapshots.read_manifest(plugin_dir)["name"]
    b = snapshots.take(plugin_dir, workspace) if b_ref is None else snapshots.resolve(b_ref, name, workspace)
    a = snapshots.resolve(a_ref, name, workspace)
    for snap in (a, b):
        _check_source(snap, allowed_roots)
    suite = b.plugin_dir / "evals" / skill
    if not suite.is_dir():
        raise ExperimentError(f"No eval cases at evals/{skill} in snapshot {b.id}")
    cases = sorted(
        d.name for d in suite.iterdir()
        if d.is_dir() and ((d / "prompt.md").is_file() or (d / "case.yaml").is_file())
        and fnmatch.fnmatch(d.name, case_glob or "*")
    )  # fmt: skip
    if not cases:
        raise ExperimentError(f"No case matches {case_glob!r} in evals/{skill}")
    unknown = [t for t in targets if t not in cases]
    if unknown:
        raise ExperimentError(f"Target cases not in this run: {', '.join(unknown)}")
    target_file = TOOL / "targets" / f"{name}.json"
    return Plan(name, skill, a, b, cases, targets, runs, model, target_file if target_file.is_file() else None, case_glob)


def _experiment_folder(workspace: Path, p: Plan, today: date) -> Path:
    base = workspace / p.plugin / p.skill / "ab"
    stem = f"{today.isoformat()}_{p.a.content_hash[:8]}_vs_{p.b.content_hash[:8]}"
    folder, n = base / stem, 1
    while folder.exists():
        n += 1
        folder = base / f"{stem}-r{n}"
    return folder


def retarget_versions(suite: Path, from_version: str, to_version: str) -> int:
    """Point B's graders at the arm's own output names.

    A 0.x plugin puts its version in output names (`summary_<date>_v0.3.14.md`),
    and a grader that reads one file needs a fixed path, so B's graders name B's
    version. In the A arm they must name A's version. Returns the tags replaced.
    """
    if from_version == to_version:
        return 0
    tag = re.compile(re.escape(f"_v{from_version}") + r"(?![0-9])")
    replaced = 0
    for grader in sorted(suite.glob("*/graders/*.md")):
        text = grader.read_text(encoding="utf-8")
        new, n = tag.subn(f"_v{to_version}", text)
        if n:
            grader.write_text(new, encoding="utf-8")
            replaced += n
    return replaced


def _arm_ids(rng: random.Random) -> tuple[str, str]:
    first = "".join(rng.choice(string.ascii_lowercase) for _ in range(4))
    second = first
    while second == first:
        second = "".join(rng.choice(string.ascii_lowercase) for _ in range(4))
    return first, second


def _claude_version(claude: str) -> str:
    done = subprocess.run([claude, "--version"], capture_output=True, text=True, check=False)
    return done.stdout.strip() or "unknown"


def execute(
    p: Plan, workspace: Path, max_cost_usd: float | None = None, claude: str = "claude",
    rng: random.Random | None = None, today: date | None = None,
) -> Path:  # fmt: skip
    rng = rng or random.Random()
    folder = _experiment_folder(workspace, p, today or date.today())
    snapshots.ensure_outside_plugins(folder)
    a_id, b_id = _arm_ids(rng)
    arms = {a_id: folder / "arms" / a_id, b_id: folder / "arms" / b_id}
    for arm_id, snap in ((a_id, p.a), (b_id, p.b)):
        shutil.copytree(snap.plugin_dir, arms[arm_id])
    # Same cases, graders, and inputs for both arms: taken from B, where the expected results were written.
    for part in (s.format(skill=p.skill) for s in SUITE_PARTS):
        source = p.b.plugin_dir / part
        for arm_dir in arms.values():
            shutil.rmtree(arm_dir / part, ignore_errors=True)
            if source.is_dir():
                shutil.copytree(source, arm_dir / part)
    suite_hash = _tree_hash(arms[b_id] / "evals" / p.skill)  # B's suite as written, before any retargeting
    retargeted = {"A": retarget_versions(arms[a_id] / "evals" / p.skill, p.b.version, p.a.version), "B": 0}
    arm_suite_hashes = {arm_id: _tree_hash(arm / "evals" / p.skill) for arm_id, arm in arms.items()}
    seed = rng.randrange(2**32)
    (folder / "arms.json").write_text(json.dumps({"A": a_id, "B": b_id, "seed": seed}, indent=2) + "\n")

    layer1 = None
    if p.target_file:
        layer1 = compare.layer1(compare.load_target(p.target_file), arms, a_id, b_id, folder / "layer1")

    records: dict[str, list[runner.RunRecord]] = {}
    for arm_id in sorted(arms):  # alphabetical order of random ids: A and B go first equally often
        out_dir = folder / "layer2" / arm_id
        command = runner.eval_command(
            claude, arms[arm_id], f"evals/{p.skill}", out_dir, p.runs, p.case_glob, p.model, max_cost_usd
        )
        result = runner.run_arm(command, out_dir)
        runner.collect_all(result, arms[arm_id], folder / "runs", arm_id)
        records[arm_id] = runner.records(result)

    suite_changed = any(_tree_hash(arm / "evals" / p.skill) != arm_suite_hashes[arm_id] for arm_id, arm in arms.items())
    verdicts = _verdicts(p, records[a_id], records[b_id])
    layer1_clean = layer1 is None or (layer1.aa_passed and not layer1.ab)
    ok, why = verdict.adoption(verdicts, p.targets, layer1_clean)
    cost = sum(r.cost_usd for rs in records.values() for r in rs)
    meta = {
        "plugin": p.plugin, "skill": p.skill, "date": (today or date.today()).isoformat(),
        "A": {"snapshot": p.a.id, "version": p.a.version}, "B": {"snapshot": p.b.id, "version": p.b.version},
        "cases": p.cases, "targets": p.targets, "runs": p.runs, "model": p.model, "suite_hash": suite_hash,
        "grader_version_tags_retargeted": retargeted, "suite_changed_during_run": suite_changed, "claude_version": _claude_version(claude), "cost_usd": round(cost, 4),
        "verdicts": verdicts, "adoption": {"may_adopt": ok, "reason": why},
    }  # fmt: skip
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "verdict.md").write_text(_verdict_md(p, meta, layer1, records[a_id], records[b_id]), encoding="utf-8")
    blind.build(folder)
    _append_index(folder.parent, folder.name, meta)
    return folder


def _counts(case: str, runs: list[runner.RunRecord]) -> tuple[int, int]:
    """(runs that passed every grader, runs made) for one case of one arm."""
    mine = [r for r in runs if r.case == case]
    return sum(1 for r in mine if r.passed), len(mine)


def _verdicts(p: Plan, a_runs: list[runner.RunRecord], b_runs: list[runner.RunRecord]) -> dict[str, str]:
    out = {}
    for case in p.cases:
        (k_a, n_a), (k_b, n_b) = _counts(case, a_runs), _counts(case, b_runs)
        if n_a != n_b or n_a == 0:
            out[case] = f"{verdict.HOLD} (runs made: A {n_a}, B {n_b})"
        else:
            out[case] = verdict.case_verdict(k_a, k_b, n_a)
    return out


def _verdict_md(p: Plan, meta: dict, layer1: compare.Layer1Result | None, a_runs, b_runs) -> str:
    lines = [
        f"# A/B: {p.skill} ({meta['date']})", "",
        "| | A | B |", "|---|---|---|",
        f"| Snapshot | `{p.a.id}` | `{p.b.id}` |", f"| Version | {p.a.version} | {p.b.version} |", "",
        f"Runs per case and arm: {p.runs}. Model: {p.model or 'default'}. Claude Code: {meta['claude_version']}. "
        f"Cost: ${meta['cost_usd']}. Suite hash: `{meta['suite_hash'][:12]}`"
        + (" (CHANGED during the run)" if meta["suite_changed_during_run"] else "") + "."
        + (f" Version tags in A's grader paths changed from {p.b.version} to {p.a.version}: "
           f"{meta['grader_version_tags_retargeted']['A']}." if meta["grader_version_tags_retargeted"]["A"] else ""), "",
        "## Layer 1: script output", "",
    ]  # fmt: skip
    if layer1 is None:
        lines.append("Skipped: no target file for this plugin.")
    else:
        lines.append(f"A/A check: {'passed' if layer1.aa_passed else 'FAILED'} "
                     f"({', '.join(f'{len(d)} differences' for d in layer1.aa.values())}).")  # fmt: skip
        lines.append(f"Same fixtures in A and B: {'yes' if layer1.same_fixtures else 'no'}.")
        if layer1.ab is None:
            lines.append("A/B comparison not made: an arm differs from itself, so differences could not be read.")
        elif not layer1.ab:
            lines.append("A/B: no difference.")
        else:
            lines += [f"A/B: {len(layer1.ab)} differences (file | place | count):", ""]
            lines += [f"- {d.line()}" for d in layer1.ab[:50]]
    lines += ["", "## Layer 2: eval cases", "", "| Case | Role | A passed | B passed | Verdict |", "|---|---|---|---|---|"]
    for case in p.cases:
        (k_a, n_a), (k_b, n_b) = _counts(case, a_runs), _counts(case, b_runs)
        role = "target" if case in p.targets else "regression"
        lines.append(f"| {case} | {role} | {k_a}/{n_a} | {k_b}/{n_b} | {meta['verdicts'][case]} |")
    failed = [(arm, r) for arm, rs in (("A", a_runs), ("B", b_runs)) for r in rs if not r.passed]
    if failed:
        lines += ["", "Failed graders:", ""]
        for arm, r in failed:
            names = [g["name"] for g in r.graders if not g["passed"]]
            lines.append(f"- {arm} {r.case} r{r.number}: {', '.join(names) or r.error or 'no grader detail'}")
    lines += [
        "", "## Adoption", "",
        f"B may be adopted: {'yes' if meta['adoption']['may_adopt'] else 'no'}. {meta['adoption']['reason']}.",
        "", "## Blind comparison", "", "Not revealed yet. Open blind.html, vote, then run `reveal`.", "",
    ]  # fmt: skip
    return "\n".join(lines)


def _append_index(ab_dir: Path, name: str, meta: dict) -> None:
    index = ab_dir / "INDEX.md"
    if not index.exists():
        index.write_text("# A/B experiments\n\n| Experiment | A | B | Cases | Runs | Model | Verdicts | B may be adopted |\n"
                         "|---|---|---|---|---|---|---|---|\n", encoding="utf-8")  # fmt: skip
    verdicts = "; ".join(f"{c}: {v}" for c, v in meta["verdicts"].items())
    row = (f"| {name} | {meta['A']['snapshot']} | {meta['B']['snapshot']} | {len(meta['cases'])} | {meta['runs']} "
           f"| {meta['model'] or 'default'} | {verdicts} | {'yes' if meta['adoption']['may_adopt'] else 'no'} |\n")  # fmt: skip
    with index.open("a", encoding="utf-8") as f:
        f.write(row)


__all__ = ["ExperimentError", "Plan", "execute", "plan"]
