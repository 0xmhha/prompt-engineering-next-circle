# Scoring rules, tiers and validation (scorecard 0.2.0)

## Contents

- Input contract
- Cut-off at the as-of date
- Rules
- Employee tiers
- Team tiers
- What is never written out
- Validation on the sample workbook
- Changing the scorecard

## Input contract

`scripts/hr_risk.py` reads one `.xlsx` workbook with the layout of the HR sample
workbook. Only these sheets and columns are read.

| Sheet | Columns | Use |
|---|---|---|
| `v_employees_current` | `employee_id`, `as_of`, `division_name`, `org_unit_name`, `job_family`, `employment_type`, `employment_status`, `hire_date`, `contract_end_date` | Population, grouping, contract end |
| `v_attendance_monthly` | `employee_id`, `pay_month`, `late_count`, `absent_days`, `overtime_hours` | Rules; overtime for the hypothesis check only |
| `hr_performance_reviews` | `employee_id`, `cycle_id`, `status`, `self_score`, `final_rating`, `finalized_at` | Rules |
| `hr_promotion_reviews` | `employee_id`, `result`, `decided_at` | Rules |
| `hr_compensation_history` | `employee_id`, `effective_from`, `effective_to`, `base_annual_krw10k`, `band_min_krw10k`, `band_max_krw10k` | Rules |
| `hr_training_enrollments` | `employee_id`, `status`, `completed_at`, `hours` | Rules |
| `퇴사라벨` (optional) | `employee_id`, `left_date`, `left_type` | Validation only |
| `hr_employees` (optional) | `employee_id`, `sex`, `birth_date` | Fairness audit only |

`employee_id` is used to join sheets in memory and is never written out. A
missing required sheet or column stops the run with exit code 2 and names it.

## Cut-off at the as-of date

The as-of date is the single value in `v_employees_current.as_of`. Every record
dated after it is skipped and counted under `data_quality`. In the sample this
removes 532 attendance rows (up to 2026-07) and 161 reviews finalized after
2026-04-30.

## Rules

Each rule adds 1 point; maximum 10. Windows are the 12 months up to the as-of
month.

| Code | Label | Fires when |
|---|---|---|
| `late_5plus` | 지각 5회 이상 | late count ≥ 5 |
| `late_7plus` | 지각 7회 이상 | late count ≥ 7 (adds to the above) |
| `absent` | 결근 | absent days ≥ 1 |
| `low_training` | 교육 이수 적음 | completed training ≤ 8 hours; skipped for people hired inside the window |
| `promotion_held` | 승진 보류 | a promotion review with result `보류` on or before the as-of date |
| `rating_drop` | 평가 등급 하락 | latest finalized rating below the previous one (S=5 … D=1) |
| `expectation_gap` | 자기평가와 차이 | latest self score ≥ final rating + 1 |
| `compa_lt_0.97` | 연봉 밴드 하단 | base pay ÷ band midpoint < 0.97 |
| `compa_lt_0.92` | 연봉 밴드 크게 하단 | same ratio < 0.92 (adds to the above) |
| `pay_stale` | 기본급 정체 | ≥ 12 months since the current pay record started |

The thresholds come from the prototype scorecard in the HR Insight draft spec
and were set after looking at the sample workbook.

## Employee tiers

- **Calibration (first run):** cut-offs are the scores at the 20th and 50th
  percentile from the top, so about 20% land in 상 and 30% in 중. Ties at a cut
  go to the higher tier. A cut that falls on 0 is raised to 1, so a score of 0 is
  always 하. Saved to `<out-root>/calibration.json`.
- **Later runs:** the saved cut-offs are reused, so tier sizes can move from month
  to month. A new scorecard version, or `--recalibrate`, sets new cut-offs.
- Sample calibration (2026-04-30): 상 ≥ 5 points, 중 ≥ 3 points.

## Team tiers

- 상: the team's share of 상 members is at least 1.5 × the company share, and the
  team has at least 2 people in 상.
- 하: the team's share is at most 0.5 × the company share.
- 중: everything else.
- Teams under 5 people are not classified and their counts are hidden.

## What is never written out

Names, employee IDs, sex, age and birth date, nationality, marital status,
residence, survey answers and exit labels. The individual table uses row
numbers (`R0001` …) that change every run and cannot be traced back. Division and
team names are replaced with `5명 미만` when the group is smaller than 5.

## Validation on the sample workbook

Run on 2026-12-07 (186 employees, as-of 2026-04-30). The thresholds were picked
on the same workbook, so this is not an out-of-sample test.

| Check | Result |
|---|---|
| 180-day voluntary exit: 상 / 중 / 하 / all | 21/46 (45.7%) / 18/67 (26.9%) / 7/73 (9.6%) / 46/186 (24.7%) |
| 90-day voluntary exit: 상 / 중 / 하 / all | 9/46 (19.6%) / 10/67 (14.9%) / 3/73 (4.1%) / 22/186 (11.8%) |
| 상 ≥ 1.5 × overall (180 days) | Pass (1.85×) |
| 상 > 중 > 하 (180 days) | Pass |
| Single-signal baselines (180 days) | Late ≥ 5 only: 32/91 (35.2%); pay band low only: 25/66 (37.9%) |
| Hypothesis: overtime rose ≥ 1.2× | 5/26 (19.2%) vs 39/145 (26.9%) without: rejected, not a rule |
| Hypothesis: tenure band | <1y 16.2%, 1–3y 22.6%, 3–5y 37.5%, 5–8y 12.5%, 8y+ 35.9%: not monotone, context only |
| Counterexamples | 7 people in 하 left; 25 people in 상 stayed |
| Fairness audit (상 share vs overall 24.7%) | 남 30.0% (1.21×), 여 19.8% (0.80×); <30 19.5%, 30대 30.3%, 40+ 20.0% |

The audit shows 상 leaning toward men and people in their 30s even though
neither attribute is scored. The likely route is through rules that depend on
grade and tenure (promotion review, rating history). This is not confirmed.

## Changing the scorecard

Edit the constants or the `Driver` table in `scripts/hr_risk.py`, raise
`SCORECARD_VERSION`, run the tests, then run with `--recalibrate`. Do not move
people between tiers by hand.
