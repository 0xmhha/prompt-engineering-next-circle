---
name: hr-risk
description: Monthly turnover-risk report from an HR Excel workbook. Sorts employees and teams into 상/중/하, writes an Excel report with the reasons behind each tier and no names or employee IDs, and returns a tier table and a three-line summary. Use when an HR user gives the monthly HR workbook (.xlsx) and asks about turnover or flight risk, e.g. "이번 달 퇴직 위험 분석해줘", "퇴사 위험 상중하로 나눠줘", "이직 위험 높은 팀 알려줘", "monthly attrition risk report", "flight risk tiers from this HR file". Works only with the HR sample workbook layout (v_employees_current and related sheets).
metadata:
  layer: entry
  stage: understand
---

# hr-risk

At the start of each month an HR user hands over the employee workbook. They
get back a 상/중/하 table and a three-line summary, plus an Excel report that
shows the reasons behind every tier. `scripts/hr_risk.py` does every count and
every tier, so the same workbook always gives the same result. Your part is the
judgment: read what the script found, check that it can be trusted, and turn it
into a summary and actions an HR team can use.

The workbook holds personal data. The script never writes names or employee IDs,
and prints only aggregates. Keep it that way. Do not open the workbook or paste
the individual sheet into the conversation. That keeps the report shareable
inside HR and keeps personal data out of the model.

## Requirements

- Python 3.11 or later, standard library only. Nothing to install.
- Command, run from the working folder with this skill's directory as `<skill-dir>`:

  ```bash
  python3 -I <skill-dir>/scripts/hr_risk.py <workbook.xlsx> --out-root out/hr-risk
  ```

  Add `--recalibrate` only when step 6 says so.
- Output in `out/hr-risk/<as-of>/`: `hr_risk_report.xlsx` (sheets 요약, 조직별,
  개인별, 위험요인, 판단기준, 검증, 데이터점검) and `hr_risk_summary.json`. The same
  JSON is printed to stdout. Tier cut-offs are kept in
  `out/hr-risk/calibration.json`.
- Exit code 0 on success. Exit code 2 means the workbook does not match the
  expected layout, and the message names the missing sheet or column.

Rules, tiers, the input contract and the sample validation are in
[references/scoring-rules.md](references/scoring-rules.md). Actions per driver,
with their evidence, are in [references/actions.md](references/actions.md).

## Analysis manual

Follow the six steps in order. Each step lists when it is done and where to go
back to if a check fails.

- [ ] **1. Define the question.** The target is voluntary exit within 180 days of
  the as-of date, with 90 days reported alongside. The population is everyone in
  `v_employees_current` on that date, and the outputs cover employees and teams.
  Contract ends and involuntary exits are not risk; contracts ending within 90
  days are counted separately. Get the workbook path from the user and run the
  command above. Done when the script exits 0 and `as_of` is the month the user
  meant. On exit 2, tell the user what is missing in the script's words and
  stop; do not guess a column mapping. If the as-of date is not the month the
  user expected, ask before going on.

- [ ] **2. Understand the data.** Read `data_quality` in the summary. Report
  records skipped because they are dated after the as-of date. Also report
  duplicates, pay records that start before the hire date, and fields with
  no contrast (for example, every promotion review held). Done when each count
  and note is either in the report or judged harmless, with the reason. If a
  count is large enough to change the picture, say so before any tier numbers.

- [ ] **3. Check the hypotheses.** The scorecard rules are the hypotheses that
  were kept. `validation.hypotheses` shows the ones that were tested and left
  out. Overtime rises and tenure did not hold on the sample. When the user
  suggests a new factor, compare exit rates with and without it the same way.
  Present it as a proposal to change the scorecard (step 6), not as a change to
  this month's tiers. Done when every factor the user raised has a rate with
  counts and a keep or drop verdict.

- [ ] **4. Verify.** When `validation` is present, report:
  - whether both criteria pass: 상 at least 1.5× the overall rate, and 상 > 중 > 하;
  - the single-signal baselines;
  - the counterexamples (하 who left, 상 who stayed) and their drivers;
  - any group in `fairness_audit` whose ratio is below 0.8 or above 1.25.

  If a criterion fails, put that first in the report and do not soften it. If
  `validation` is null, say that this month has no exit records and that the
  tiers are unchecked. Always state the limits. The thresholds were set on the
  sample workbook, and market pay, job offers and life events are not in the
  data. Done when each item is in the report.

- [ ] **5. Connect to action.** Group 상 by its most common drivers and give one
  supportive action per group from references/actions.md, with its evidence
  strength and how many people it covers. Start with the teams in team tier 상.
  Actions are conversations, reviews and offers only. Never suggest withholding
  work, promotion or training because of a tier. Done when every action is
  tied to a driver and a headcount.

- [ ] **6. Reuse.** Use the same `--out-root` every month. The script then reuses
  the cut-offs and compares with the last run. Use `--recalibrate` only when the
  scorecard version changed or HR asks for new cut-offs, and say so in the
  report. Changing a rule means editing `scripts/hr_risk.py`, raising
  `SCORECARD_VERSION`, and running `python3 -m unittest discover -s <skill-dir>/tests`.
  Do not move people between tiers by hand. Done when the report names the
  calibration date it used.

## Report template

Write in Korean unless the user asks otherwise.

```markdown
## 3줄 요약
<three_line_summary, the three lines as the script wrote them>

## 위험도 분포 (기준일 <as_of>)
| 구간 | 인원 | 비율 | 지난 분석 대비 |
|---|---|---|---|
| 상 | … | … | … |
| 중 | … | … | … |
| 하 | … | … | … |

## 주의가 필요한 조직
<teams in team tier 상 with 상/n; suppressed teams named as suppressed>

## 위험 판단 근거
<top drivers in 상 vs 하, each with its rule from the 판단기준 sheet>

## 검증
<step 4 in two to four lines>

## 권장 조치
<step 5>

## 결과 파일
<path of hr_risk_report.xlsx>; 개인별 시트는 이름과 사번 없이 번호로만 표시
```

Every number in the report comes from the summary JSON. Do not round it
differently or recount it.

## Questions about individuals

The individual sheet has row numbers (`R0001` …) instead of names or IDs, and
the numbers change every run. When the user asks who someone is, explain that
the result files do not identify people by design. HR can find the person in
the HR system using the team, job family and drivers. Do not look up names in
the workbook for them.

## Boundaries

- **Protected attributes stay out of the score.** If asked to add sex, age,
  marital status, nationality or residence, decline. Explain that the tier would
  then reflect who a person is rather than what is happening at work. Point to
  the fairness audit in the 검증 sheet instead.
- **Survey answers and exit labels stay out of the score.** Survey responses are
  usually promised confidentiality. Exit labels are the outcome the score tries
  to anticipate, so they are used only to check it.
