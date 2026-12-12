# skill-ab: Design

Status: agreed and built (2026-12-11).

## Commands

`tools/skill-ab/skill_ab.py`, Python 3.11 standard library only. `<ws>` is
`../.workspace` relative to the repository root.

| Command | What it does |
|---|---|
| `snapshot --plugin <dir>` | Copies the plugin folder to `<ws>/<plugin>/_snapshots/<version>_<hash8>/` unless that folder exists, and prints its id (D-02) |
| `run --plugin <dir> --skill <name> --a <snapshot id or dir> --b <snapshot id or dir> [--case <glob>] [--target <case>...] [--runs 3] [--model <m>] [--max-cost-usd <usd>] [--dry-run]` | Snapshots both sides, runs layer 1 and layer 2, writes the verdict and the blind page |
| `reveal --experiment <dir> --votes <csv>` | Joins the votes with the arm mapping and adds the blind result to the verdict |
| `list --plugin <name> [--skill <name>]` | Prints the experiment index |

## Snapshots (D-02)

- The hash is SHA-256 over the sorted relative paths and file contents. It skips
  `__pycache__/`, `.DS_Store`, and any `results/` folder under an eval directory.
- `snapshot.json` beside the copy holds the version, the hash, the git HEAD, an
  uncommitted-changes flag, and the time.
- `--b` defaults to the plugin folder as it is now; its snapshot is taken at the
  start of `run`, so the B of one experiment is available as the A of the next.

## Experiment folder

```
<ws>/<plugin>/<skill>/ab/<YYYY-MM-DD>_<hashA8>_vs_<hashB8>[-r<N>]/
  meta.json        snapshots, versions, git HEADs, model, runs, cases, targets,
                   suite hash, claude version, cost
  arms.json        which neutral arm id is A and which is B
  arms/<id>/       copies of the two snapshots under neutral ids; runs load these
  layer1/          A/A results per arm, then the A/B comparison
  layer2/<id>/     aggregate-result.json from the eval command
  runs/<case>/<id>/r<N>/
                   reply.md, trace.jsonl, and the run's result/ files (never private/)
  verdict.md       pass counts and verdict per case, layer 1 summary, adoption line
  blind.html       the blind comparison page
```

Arm ids are random 4-letter ids. Nothing inside `arms/`, `layer2/`, `runs/`, or
`blind.html` names A or B; only `arms.json`, `meta.json`, and `verdict.md` do.

## Layer 1: script output (D-04)

Each skill declares how to run its scripts on fixed fixtures in
`tools/skill-ab/targets/<plugin>.json` (for hr-plugin: analyze on the synthetic
workbook; make-dashboard on that analysis result, share version only).

1. For each arm, run the scripts twice into `layer1/<id>/aa-1` and `aa-2` and
   compare. Any difference stops the experiment: the arm is not deterministic and
   an A/B difference could not be read.
2. Compare `aa-1` of A with `aa-1` of B and list the differences.

Comparison reads only `result/` (R-10). Masking: every `P-<digits>` becomes `P-*`,
including inside longer strings; `_v<version>` and `-r<N>` in names and in the
dashboard's `source_name` become `_v*`. Workbooks are compared cell by cell after
masking; JSON by key path; HTML as masked text. A difference is reported by file,
sheet or key path, and count, not by value.

## Layer 2: skill behaviour (D-01)

For each arm, one eval command:

```
claude plugin eval <exp>/arms/<id> --eval-dir evals/<skill folder> --case <glob>
  --runs <n> --ablation none --no-publish --output-dir <exp>/layer2/<id>
  --json <exp>/layer2/<id>/run.json --keep-temp --scaffold --trust-plugin
  --allow-tools Bash Write Edit [--model <m>] [--max-cost-usd <usd>]
```

- `--scaffold` and `--trust-plugin` are passed because the plugin and its eval
  cases are the user's own; the tool refuses a plugin folder outside this
  repository.
- After the command, the tool copies from each kept temporary folder the trace,
  the final reply, and the run's `result/` files into `runs/`, then deletes the
  temporary folders. `private/` is not copied.
- A run passes when its score is 1 (every grader passed). Graders are the cases'
  own and are fixed before the run (R-6).
- Eval cases live in `evals/<skill folder>/<case>/` at the plugin root:
  `claude plugin eval` refuses an eval folder inside `skills/` (hr-plugin D-30).
- Grader types (Claude Code docs, `plugin-evals`): `regex` (on the reply, the
  trace, the list of created files, or one file's contents after the run),
  `tool_used`, `tool_order`, `file_exists` are deterministic and free; `llm` and
  `baseline` are judged by a model. There is no grader that runs a command or
  checks an exit code. An `llm` grader with `focus: trace` sees only the first 12
  and last 12 messages; a `regex` on `trace` sees all of it. A file target takes a
  fixed path, not a glob (checked by a probe on 2026-12-11), so hr-plugin's graders
  name the current version in file paths, and `run` rewrites B's version tag to
  A's in the A arm's graders (recorded in `meta.json`). Expected values that a file shows (for example a count in
  `analysis.json`) are checked with `regex` on that file, not with `llm`.

## Verdict (handbook 9-4)

Per case, with k_A and k_B the passing runs out of n:

| Condition | Verdict |
|---|---|
| k_A = k_B = n | Tie |
| k_A = k_B = 0 | Hold |
| k_A = k_B, otherwise | Tie, marked unstable |
| k_B > k_A | B wins |
| k_A > k_B | A wins |

Adoption line: B may be adopted when no case wins for A and every `--target` case
is "B wins" or a full-pass tie, and layer 1 shows no difference outside what the
change intended. The tool states the rule's result; the person decides.

## Blind page (D-03)

- One self-contained `blind.html`, written from `runs/`. A Content-Security-Policy
  meta tag allows no network source; dashboards are shown in sandboxed iframes
  through `srcdoc`.
- For each case and run number, the A and B outputs go left and right in an order
  drawn from a seed stored in `arms.json`. Shown: the reply, the report, and the
  dashboards in `result/`. Version strings are masked as in layer 1.
- Votes (왼쪽, 동률, 오른쪽, note) are kept in the page and exported as `votes.csv`
  with a neutral pair id.
- `reveal` maps pair ids and sides back to A and B and appends the blind tally to
  `verdict.md`.

## Index

`<ws>/<plugin>/<skill>/ab/INDEX.md` gets one line per experiment: date, A and B
snapshot ids and versions, cases, runs, model, per-case verdicts, adoption line.

## Safety checks in the tool

- Refuses an output folder inside any folder that holds `.claude-plugin/plugin.json`.
- Every eval command line includes `--no-publish` (tested).
- Never opens a path with a `private` segment (tested with a planted marker).
- Runs its own scripts with `sys.dont_write_bytecode`, and runs a plugin's
  scripts with `python3 -B`.

## Residual risk

The arm copies keep their own `plugin.json` version, because the version changes
file names and the code paths of a 0.x plugin. A run's reply can therefore show a
version to the per-run grader. The grader judges one run at a time and is not told
there is an experiment, so a version string does not tell it which arm is new.

## Tests

- Unit: snapshot hash and skips, masking, workbook and JSON comparison, verdict
  table, adoption rule, blind page has no `http` source and no arm name, `reveal`
  mapping, no `private/` read.
- Orchestration: a stub `claude` executable on `PATH` that records its arguments
  and writes a fake `aggregate-result.json`, so `run` is tested without cost.
- Live smoke: A = B on one case, one run, Haiku; expected verdict tie, nothing
  written inside the plugin, nothing published.
