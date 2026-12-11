# hr-plugin

HR analysis skills for Claude Code. Plan and decisions: [PLAN.md](PLAN.md).

## Skills

| Skill | What it does |
|---|---|
| [`analyze-hr-attrition-risk`](skills/analyze-hr-attrition-risk/SKILL.md) | Monthly resignation-risk analysis. Reads an HR workbook, grades employees and teams 상/중/하 for voluntary resignation within 90 days, and writes a result Excel and a summary report with the reasons behind each grade. |
| [`make-dashboard`](skills/make_dashboard/SKILL.md) | Turns an analyze-hr-attrition-risk result workbook into two offline HTML dashboards: one for the HR specialist (names only when the HR workbook is given, kept in `private/`) and a team-level share version. |

## Install

```bash
claude plugin marketplace add <path to this folder>
claude plugin install hr-plugin@hr-plugin-local --scope user
```

Start a new session after installing.

## Privacy

- The analysis runs locally in Python. It makes no network call.
- The model never reads the input workbook. It reads only pseudonymized output.
- Result files carry pseudonyms (`P-017`), never names or employee numbers. A
  `check` command scans the result folder and fails if one slips in.
- The pseudonym-to-employee map is written to a separate `private/` folder for
  HR. Keep it on the local machine and out of version control.
- Protected attributes (sex, age, marital status, sick leave, and others), leave
  status, and survey answers are never used in scoring.
- The share dashboard holds team-level panels only. The build fails, writing
  nothing, if it finds a name, employee number, pseudonym, or external URL in it.

## Requirements

Python 3.11 or later. Standard library only; nothing to install.

## Run without Claude

```bash
python3 skills/analyze-hr-attrition-risk/scripts/hr_risk.py analyze --input <workbook.xlsx> --reference-date 2026-04-30 --out out/analyze-hr-attrition-risk
python3 skills/analyze-hr-attrition-risk/scripts/hr_risk.py check --run out/analyze-hr-attrition-risk/<run folder> --input <workbook.xlsx>
```

`analyze` prints the run folder it created.

```bash
python3 skills/make_dashboard/scripts/make_dashboard.py build --result out/analyze-hr-attrition-risk/<run folder>/result/hr_attrition_risk_<date>.xlsx [--input <workbook.xlsx>]
```

## Tests

```bash
python3 -B -m unittest discover -s tests -v
(cd skills/make_dashboard && python3 -B -m unittest discover -s tests -v)
```

The dashboard filter test needs Node; without it that test is skipped. `-B` keeps
the test run from writing `__pycache__/` inside the plugin (PLAN.md D-28); the
skill scripts turn bytecode off themselves.

Test data is synthetic. `fixtures/synthetic/` holds a generated workbook for a
fictional company; it is not real company data.

## Evals

Run names: the run folder and every file in `result/` carry the reference date,
for example `result/hr_attrition_risk_2026-04-30.xlsx`. While the plugin version is
0.x they also carry the version (`2026-04-30_v0.3.5/`,
`hr_attrition_risk_2026-04-30_v0.3.5.xlsx`), so results of successive development
versions sit side by side. From 1.0.0 the version is dropped. While the version is
0.x, rerunning a stem whose run folder exists keeps it and writes `<stem>-r2/`,
`<stem>-r3/`, and so on; the files inside and the dashboards carry the same suffix
(PLAN.md D-27). `--overwrite` replaces `<stem>/` itself.

During development, run both skills from the repository root with
`--out ../.workspace/hr-plugin/<skill>`, so results land outside the repository next to
the runs of earlier versions (PLAN.md D-26). Without `--out` they land in
`out/analyze-hr-attrition-risk/` under the current folder.
Both scripts exit 2 if an output folder is inside a plugin folder: installing the
plugin copies the whole folder, results included, into the plugin cache.

Eval runs (skill-creator workspaces) live in `../.workspace/hr-plugin/<skill>/`,
relative to the repository root, outside the plugin for the same reason. The
repository's `.gitignore` still lists `out/` and `.workspace/` in case either is
created inside it.

`evals/analyze-hr-attrition-risk/` holds the skill-creator eval cases. Results are in
[`evals/analyze-hr-attrition-risk/RESULTS.md`](evals/analyze-hr-attrition-risk/RESULTS.md).
`evals/make_dashboard/` holds the make-dashboard cases (4 cases; with the
skill 25/25 assertions passed, without it 15/25).

Each case's `place-files.sh` builds the files named on its prompt's `Input files:`
line in the run's working folder with `fixtures/eval_inputs.py`: the synthetic
workbook, the same workbook without one sheet, or an analyze result made from it
by this plugin's own script. No input copies are kept beside the cases.
`claude plugin eval` runs the scaffold only with `--scaffold`. The cases sit outside
`skills/` because `claude plugin eval` refuses an eval folder inside a loaded
component folder (PLAN.md D-30). Always pass `--output-dir` outside the plugin;
without it the command writes its results to `evals/results/` inside the plugin.

Graders that judge a file read that file (PLAN.md D-31): an `llm` grader with
`focus: trace` sees only the first 12 and last 12 messages of a run, so it can miss
a report written in the middle. A file grader takes a fixed path, and output names
carry the version while it is 0.x, so file paths in graders name the current
version. When you bump the version, update them too; `tests/test_eval_graders.py`
fails until you do. Rules about what the agent must not open or change are
`tool_used` graders with `max: 0` (PLAN.md D-32); their patterns are tested with
commands that must and must not match in the same test file.

```bash
# from the plugin folder, after changing "version" in .claude-plugin/plugin.json from 0.3.15 to 0.3.16:
grep -rl "_v0.3.15" evals | xargs sed -i '' 's/_v0\.3\.15/_v0.3.16/g'
```

### Comparing versions

To check that a skill change helps and breaks nothing, use
[`tools/skill-ab`](../../tools/skill-ab/README.md) from the repository root:
snapshot the plugin before the edit, edit, then run both versions on the same
cases. It compares the scripts' output on the synthetic workbook
(`tools/skill-ab/targets/hr-plugin.json`), runs the eval cases for both versions,
and writes a verdict and a blind comparison page under
`../.workspace/hr-plugin/<skill>/ab/`.
