# Scoring rules and input contract

## Contents

- Input contract
- Cut-off at the as-of date
- Rules
- Tiers
- What is never used
- Check on the sample workbook

## Input contract

`score_risk.py` reads one `.xlsx` workbook with the layout of the HR sample
workbook (`HR_합성데이터_픽스쳐랩스_2026-04-30.xlsx`). It reads only these sheets
and columns; other sheets and columns are ignored.

| Sheet | Columns |
|---|---|
| `v_employees_current` | `employee_id`, `as_of`, `division_name`, `org_unit_name`, `job_family`, `grade_level`, `employment_type`, `employment_status`, `hire_date` |
| `v_attendance_monthly` | `employee_id`, `pay_month`, `late_count`, `absent_days` |
| `hr_performance_reviews` | `employee_id`, `cycle_id`, `status`, `self_score`, `final_rating`, `finalized_at` |
| `hr_promotion_reviews` | `employee_id`, `result`, `decided_at` |
| `hr_compensation_history` | `employee_id`, `effective_from`, `effective_to`, `base_annual_krw10k`, `band_min_krw10k`, `band_max_krw10k` |
| `hr_training_enrollments` | `employee_id`, `status`, `completed_at`, `hours` |

Dates may be Excel serial numbers or ISO dates. A missing sheet or column stops
the script with exit code 2 and names what is missing. A workbook with another
layout is not supported; it needs a column mapping, which this skill does not do.

## Cut-off at the as-of date

The as-of date is the single value in `v_employees_current.as_of`. Every record
dated after it is skipped and counted in `data_quality`. The sample workbook
holds attendance up to 2026-07 and 2026-H1 reviews finalized in July 2026; using
them would score people with information from after the as-of date.

## Rules

Each rule adds 1 point. Maximum score: 10. The windows are the 12 months up to
and including the as-of month.

| Code | Fires when | Why it is in the scorecard |
|---|---|---|
| `late_5plus` | late count ≥ 5 in the window | Attendance change as a disengagement signal |
| `late_7plus` | late count ≥ 7 (adds to the above) | Stronger version of the same signal |
| `absent` | absent days ≥ 1 in the window | Same |
| `low_training` | completed training ≤ 8 hours in the window; skipped for people hired inside the window | Low development investment |
| `promotion_held` | a promotion review with result `보류` on or before the as-of date | Missed promotion, career setback |
| `rating_drop` | latest finalized rating lower than the previous one | Rating shock |
| `expectation_gap` | latest self score ≥ final rating + 1 (S=5 … D=1) | Perceived unfairness |
| `compa_lt_0.97` | base pay ÷ band midpoint < 0.97 | Pay below the band midpoint |
| `compa_lt_0.92` | same ratio < 0.92 (adds to the above) | Clearly below the midpoint |
| `pay_stale` | 12 months or more since the current pay record started | Pay stagnation |

The thresholds come from the prototype scorecard in the HR Insight draft spec.
They were chosen after looking at the sample workbook, so treat them as a
starting point. To change one, edit the constant at the top of the script and
rerun; do not adjust scores by hand.

## Tiers

- 상: the top 20% by score. 중: the next 30%. 하: the rest.
- People with the same score always land in the same tier. A tie at a boundary
  goes to the higher tier, so 상 and 중 can be larger than 20% and 30%.
- A score of 0 is always 하.
- The summary reports the actual sizes and the lowest score in each tier.

## What is never used

Names, sex, birth date and age, nationality, marital status, residence, survey
answers, and the `퇴사라벨` exit labels. Group counts for teams or divisions with
fewer than 5 people are suppressed in the summary.

## Check on the sample workbook

Run once on 2026-12-07 against the `퇴사라벨` sheet (186 employees, as-of
2026-04-30). This is not an out-of-sample test, because the thresholds were
picked on the same workbook.

| Tier | People | Left voluntarily within 180 days | Within 90 days |
|---|---|---|---|
| 상 | 46 | 21 (45.7%) | 9 (19.6%) |
| 중 | 67 | 18 (26.9%) | 10 (14.9%) |
| 하 | 73 | 7 (9.6%) | 3 (4.1%) |
| All | 186 | 46 (24.7%) | 22 (11.8%) |
