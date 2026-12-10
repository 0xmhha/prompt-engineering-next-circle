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
python3 -m unittest discover -s tests -v
(cd skills/make_dashboard && python3 -m unittest discover -s tests -v)
```

The dashboard filter test needs Node; without it that test is skipped.

Test data is synthetic. `fixtures/synthetic/` holds a generated workbook for a
fictional company; it is not real company data.

## Evals

Run names: the run folder and every file in `result/` carry the reference date,
for example `result/hr_attrition_risk_2026-04-30.xlsx`. While the plugin version is
0.x they also carry the version (`2026-04-30_v0.3.5/`,
`hr_attrition_risk_2026-04-30_v0.3.5.xlsx`), so results of successive development
versions sit side by side. From 1.0.0 the version is dropped.

Run both skills from the repository root, so results land in `<repo>/out/analyze-hr-attrition-risk/`.
Both scripts exit 2 if an output folder is inside a plugin folder: installing the
plugin copies the whole folder, results included, into the plugin cache.

Eval runs (skill-creator workspaces) live in `<repo>/.workspace/hr-plugin/<skill>/`,
outside the plugin for the same reason. Both `out/` and `.workspace/` are gitignored.

`skills/analyze-hr-attrition-risk/evals/` holds the skill-creator eval cases. Results are in
[`skills/analyze-hr-attrition-risk/evals/RESULTS.md`](skills/analyze-hr-attrition-risk/evals/RESULTS.md).
`skills/make_dashboard/evals/` holds the make-dashboard cases (4 cases; with the
skill 25/25 assertions passed, without it 15/25).
