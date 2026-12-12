# skill-ab

Compares two versions of a skill (A: before a change, B: after) on the same eval
cases, so a skill change is judged on data. Method: chapter 9 of the Week 2
handbook, adapted as recorded in [`docs/specs/skill-ab/`](../../docs/specs/skill-ab/).

## Workflow

From the repository root:

```bash
# 1. Freeze the plugin before the edit. Prints an id such as 0.3.13_6f932f86.
python3 tools/skill-ab/skill_ab.py snapshot --plugin plugins/hr-plugin

# 2. Edit the skill. Add or fix the eval case that shows the problem, under
#    plugins/<plugin>/evals/<skill>/<case>/, with its expected values in graders.

# 3. See what would run and how many eval runs it costs, then run it.
python3 tools/skill-ab/skill_ab.py run --plugin plugins/hr-plugin \
    --skill analyze-hr-attrition-risk --a 0.3.13_6f932f86 \
    --target <case the edit fixes> --runs 3 --dry-run
python3 tools/skill-ab/skill_ab.py run ...same arguments without --dry-run...

# 4. Open blind.html in the experiment folder, vote, export votes.csv, then:
python3 tools/skill-ab/skill_ab.py reveal --experiment <experiment folder> --votes ~/Downloads/votes.csv

# All experiments of a plugin:
python3 tools/skill-ab/skill_ab.py list --plugin hr-plugin
```

`--b` defaults to the plugin folder as it is now. Both `--a` and `--b` take a
snapshot id or a plugin folder (a folder is snapshotted first).

## What `run` does

1. Snapshots both sides under `../.workspace/<plugin>/_snapshots/<version>_<hash8>/`
   (D-02) and copies them to two arm folders with random names. Both arms get B's
   eval cases, graders, and fixtures, so the expected results are the same.
2. Layer 1 (D-04), when `targets/<plugin>.json` exists: runs the scripts twice per
   arm on fixed inputs. If an arm's two runs differ, the comparison stops there.
   Otherwise it lists where A's and B's `result/` files differ (file, place, count;
   no values). Pseudonyms and version tags are masked first.
3. Layer 2 (D-01): one `claude plugin eval` per arm, `--runs` runs per case. Each
   run is a fresh `claude` child with its own temporary home and config, no
   installed plugins, no CLAUDE.md or memory, and an OS sandbox around its working
   folder. Each run's trace, final reply, and written files (never a `private/`
   folder) are copied to `runs/<case>/<arm>/r<N>/`.
4. Verdict per case from the runs that passed every grader (handbook 9-4): equal
   at full pass is a tie, equal at zero is a hold, equal in between is an unstable
   tie, otherwise the higher count wins. B may be adopted when no case wins for A,
   every `--target` case wins for B or ties at full pass, and layer 1 is clean.
   The tool never edits or adopts a skill.
5. Writes `verdict.md`, `meta.json`, `blind.html`, and a line in `INDEX.md`.

Experiment folder: `../.workspace/<plugin>/<skill>/ab/<date>_<hashA8>_vs_<hashB8>[-r<N>]/`.
Only `arms.json`, `meta.json`, and `verdict.md` say which arm is A.

## What it does not do

- It never edits or adopts a skill. Verdicts are recommendations.
- It never reads a `private/` folder.
- It writes nothing inside a plugin folder and refuses a workspace inside one.
- It runs only plugins snapshotted from this repository, because `--scaffold` and
  `--trust-plugin` run the plugin's own scripts.

## Network and cost

`snapshot`, `reveal`, `list`, and `run --dry-run` make no network call. `run`
starts `claude plugin eval` twice; each eval run is a Claude session billed to you,
and `llm` graders add judge calls. The plan line `Eval runs to make` shows the
count before anything runs; `--max-cost-usd` is passed to each eval command. The
tool always passes `--no-publish`, so no report is uploaded. `blind.html` loads
nothing from the network (Content-Security-Policy) and keeps votes in the
browser's local storage until you export them.

## Install

Python 3.11 or later, standard library only. `claude` 2.1.341 or later on `PATH`
for `run`. `--workspace <folder>` overrides the default `../.workspace` (relative
to the repository root).

## Tests

```bash
cd tools/skill-ab
python3 -B -m unittest discover -s tests -v
```

The tests use a stub `claude` that records its arguments and writes the eval
command's JSON and kept-folder layout, so they cost nothing.
