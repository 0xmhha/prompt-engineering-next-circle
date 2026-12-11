# hr-plugin

HR analysis skills for Claude Code. To change the plugin, see
[DEVELOPMENT.md](DEVELOPMENT.md); what each skill does is in [SPEC.md](SPEC.md),
and why, in [DECISIONS.md](DECISIONS.md). A Korean overview with the remaining
work is in [PLAN.md](PLAN.md).

## Skills

| Skill | What it does |
|---|---|
| [`analyze-hr-attrition-risk`](skills/analyze-hr-attrition-risk/SKILL.md) | Monthly resignation-risk analysis. Reads an HR workbook, grades employees and teams 상/중/하 for voluntary resignation within 90 days, and writes a result Excel and a summary report with the reasons behind each grade. |
| [`make-dashboard`](skills/make_dashboard/SKILL.md) | Turns an analyze-hr-attrition-risk result workbook into two offline HTML dashboards: one for the HR specialist and a team-level share version. The HR version shows names only when both the HR workbook and the same run's `private/id_map.csv` are given; that version is kept in `private/`. |

## Install

```bash
claude plugin marketplace add <path to this folder>
claude plugin install hr-plugin@hr-plugin-local --scope user
```

Start a new session after installing, or run `/reload-plugins`. To update:

```bash
claude plugin marketplace update hr-plugin-local
claude plugin update hr-plugin@hr-plugin-local
```

## Use

Ask Claude in your own words; the skill name is not needed.

- "이번 달 퇴직 위험 분석해줘. 인사 데이터는 hr_2026-04-30.xlsx 파일이야."
- "앞서 분석한 결과로 대시보드 만들어줘."

Give the reference date only if the file name does not carry it. Each run makes a
folder named after the reference date, its `<stem>`, for example `2026-04-30`. While
the plugin version is 0.x the stem also carries the version, and a rerun adds
`-r2`, `-r3`, and so on (`2026-04-30_v0.3.15-r2`).

| File | Holds | Who may see it |
|---|---|---|
| `result/summary_<stem>.md` | The Korean report with a 3-line summary | HR |
| `result/hr_attrition_risk_<stem>.xlsx` | Grades and reasons per pseudonym and team | HR |
| `result/analysis_<stem>.json` | Every number in the report | HR |
| `result/dashboard_<stem>.html` | HR dashboard with pseudonyms | HR |
| `result/dashboard_share_<stem>.html` | Team-level dashboard | Anyone you choose |
| `private/id_map.csv` | Pseudonym to employee number | The HR specialist, on this machine only |
| `private/dashboard_<stem>.html` | HR dashboard with names, when built with the HR workbook | The HR specialist, on this machine only |

The score ranks people; it is not a probability.

## Privacy

- The analysis runs locally in Python. It makes no network call.
- The skills tell the model never to open the input workbook or `private/`, and to
  read only pseudonymized output. This is an instruction to the model, not a block
  enforced while it runs.
- Result files carry pseudonyms (`P-017`), never names or employee numbers. A
  `check` command scans the files in the run's `result/` folder and fails if one
  slips in. It does not scan `private/`, which holds them by design.
- The pseudonym-to-employee map is written to a separate `private/` folder for
  HR. Keep it on the local machine and out of version control.
- Protected attributes (sex, age, marital status, sick leave, and others), leave
  status, and survey answers are never used in scoring.
- The share dashboard holds team-level panels only. The build fails, writing
  nothing, if it finds a name, employee number, pseudonym, or external URL in it.
- The plugin carries one synthetic workbook, `evals/fixtures/synthetic/`, for its
  own tests. It describes a fictional company; the skills never read it.

## Requirements

Python 3.11 or later. Standard library only; nothing to install.

## Run without Claude

```bash
python3 skills/analyze-hr-attrition-risk/scripts/hr_risk.py analyze --input <workbook.xlsx> [--reference-date YYYY-MM-DD] [--out <output root>]
python3 skills/analyze-hr-attrition-risk/scripts/hr_risk.py check --run <run folder> --input <workbook.xlsx>
```

Give `--reference-date` only for a date you chose. Without it the script takes the
date in the input file name, then the single `as_of` in `v_employees_current`, then
the last day of the previous month, and prints which ([reference date](DECISIONS.md#reference-date)). `analyze`
prints the run folder it created; its default output root is
`out/analyze-hr-attrition-risk/` under the current folder.

```bash
python3 skills/make_dashboard/scripts/make_dashboard.py build --result <run folder>/result/hr_attrition_risk_<stem>.xlsx [--input <workbook.xlsx>] [--out <folder>]
```

`<stem>` is the run folder's name (see "Use"). The HR dashboard is written
beside the result workbook (the named one in `private/`), and the share dashboard
there too unless `--out` is given.
