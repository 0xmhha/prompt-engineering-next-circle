# hr-risk

A Claude Code plugin with one skill, `hr-risk`. It sorts employees in an HR
Excel workbook into voluntary-turnover risk tiers (상/중/하) and writes a short
report: tier sizes, teams with the highest share in 상, the main drivers, and
supportive HR actions per driver.

This is a practice plugin. It is not the HR Insight product described in
`docs/specs/hr-insight/`, and it does not settle the open decisions there.

## What it does and does not do

- Scores with a fixed 10-point scorecard in `skills/hr-risk/scripts/score_risk.py`
  (attendance, training, promotion, rating, pay). Rules and thresholds:
  [`skills/hr-risk/references/scoring-rules.md`](skills/hr-risk/references/scoring-rules.md).
- Ignores every record dated after the workbook's as-of date.
- Never reads names, protected attributes, survey answers or exit labels.
- Suppresses group counts below 5 people in the summary.
- Supports only the HR sample workbook layout. Other layouts stop with exit
  code 2 and a message naming the missing sheet or column.
- Does not estimate a probability of leaving. Tiers are a ranking.

## Network

None. The script uses the Python standard library and reads one local file.
The skill sends only the aggregate summary to the model, never the workbook or
the individual file.

## Install and run

From the repository root, in Claude Code:

```
/plugin marketplace add ./plugins/hr-plugin
/plugin install hr-risk@hr-plugin
```

Then ask, for example, `~/Downloads/HR_sample.xlsx 로 퇴직 위험 상중하로 나눠줘`.

The script also runs on its own (Python 3.11+):

```bash
python3 -I plugins/hr-plugin/hr-risk/skills/hr-risk/scripts/score_risk.py <workbook.xlsx> --out out/hr-risk
```

## Tests

```bash
python3 -m unittest discover -s plugins/hr-plugin/hr-risk/tests -v
```

The tests build small synthetic workbooks in a temporary directory; no data
file is needed.

## Data

Real HR workbooks must stay outside the repository. Output goes to
`out/hr-risk/`, which `.gitignore` excludes.
