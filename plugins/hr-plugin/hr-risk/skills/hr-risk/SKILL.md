---
name: hr-risk
description: Sorts employees in an HR Excel workbook into voluntary-turnover risk tiers (상/중/하) with a fixed points scorecard, then reports tier sizes, team hotspots, the main drivers, and supportive HR actions. Use when the user gives an HR workbook (.xlsx) and asks who may leave, which teams are at risk, or how to split risk into tiers, e.g. "퇴직 위험 분석해줘", "퇴사 위험 상중하로 나눠줘", "이직 위험 높은 팀", "flight risk tiers", "turnover risk from this HR file". Works only with the HR sample workbook layout (v_employees_current and related sheets).
metadata:
  layer: entry
  stage: understand
---

# hr-risk

Turn an HR workbook into 상/중/하 turnover-risk tiers and a short report an HR
team can act on. The scoring is done by `scripts/score_risk.py`, so the same
workbook always gives the same tiers. Your part is to run it, read its summary,
and explain the result: which teams to look at, why, and what supportive
follow-up fits each driver.

The workbook holds personal data. The script runs locally and prints only
aggregates, so you never need to open the workbook or the individual file to
write the report. Keep it that way: it keeps names out of the conversation and
keeps the report at the level HR can share.

## Requirements

- Python 3.11 or later. Standard library only; nothing to install.
- Script input: the workbook path and `--out <dir>` (default `out/hr-risk`, which
  the repository ignores).
- Script output: `<out>/hr_risk_individual.csv` (one row per employee, keyed by
  `employee_id`, no names), `<out>/hr_risk_summary.json`, and the same summary
  JSON on stdout.
- Exit code 0 on success, 2 when the workbook does not match the expected
  layout; the message names the missing sheet or column.

The rules, thresholds, input contract and a check against exit labels are in
[references/scoring-rules.md](references/scoring-rules.md). Read it when the user
asks how the score works or why someone landed in a tier.

## Workflow

- [ ] **1. Find the workbook.** Get the `.xlsx` path from the user. Do not open
  it with Read; the script reads it. Done when the path exists. If the user
  has no file yet, stop and ask for one.
- [ ] **2. Run the script** from the repository or working folder, with this
  skill's directory in place of `<skill-dir>`:

  ```bash
  python3 -I <skill-dir>/scripts/score_risk.py <workbook.xlsx> --out out/hr-risk
  ```

  Done when it exits 0. On exit 2, tell the user what is missing, in the
  script's words, and that this skill supports only the sample workbook layout
  listed in scoring-rules.md. Stop there. Do not guess a column mapping.
- [ ] **3. Check the summary before using it.** Read `data_quality`. Report
  every note and any count that changes how the tiers should be read (records
  after the as-of date, missing pay bands, promotion reviews with no promoted
  cases). Done when each one is either in the report or judged harmless.
- [ ] **4. Write the report** with the template below. Choose actions from
  [references/actions.md](references/actions.md) by driver. Done when every
  number in the report comes from the summary JSON.
- [ ] **5. Answer follow-up questions.** For one person or one team, read only the
  matching rows of the individual CSV (filter by `employee_id` or `org_unit`)
  instead of loading the whole file. Refer to people by `employee_id`.

## Report template

Write in the user's language (Korean by default) with these sections:

1. **요약** — as-of date, number of employees, people and share in 상/중/하, and
   the tier rule in one line (top 20% / next 30% / rest; ties go up).
2. **조직별 현황** — the teams with the highest 상 share, each with its size (n)
   so a small team's 40% is read as 2 of 5. Name suppressed groups as
   suppressed; do not estimate their counts.
3. **주요 요인** — the drivers most common in 상, compared with 하.
4. **권장 조치** — one supportive action per main driver group, with its
   evidence strength, and how many people a first round would cover.
5. **해석할 때 주의할 점** — the tier is a ranking for starting conversations, not
   a probability of leaving; the thresholds were set on the sample workbook;
   the data quality notes from step 3; the individual file is at
   `out/hr-risk/hr_risk_individual.csv` and contains personal data, so keep it
   inside HR.

## Boundaries

- **Protected attributes stay out.** If the user asks to add sex, age, marital
  status, nationality or residence to the score, decline and explain that these
  would turn the tier into a proxy for who the person is rather than what is
  happening at work. Offer a separate fairness check of the result instead.
- **Survey answers and exit labels stay out of the score.** Survey responses
  are usually promised confidentiality, and exit labels are the outcome the
  score tries to anticipate.
- **Changing the rules means changing the script.** If the user wants different
  thresholds or tier shares, edit the constants at the top of
  `scripts/score_risk.py`, run the tests
  (`python3 -m unittest discover -s <plugin-dir>/tests`), and rerun. Do not
  re-tier people by hand.
