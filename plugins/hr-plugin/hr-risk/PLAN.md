# hr-risk — Plan

Monthly turnover-risk report for HR. On the first working days of each month an
HR user gives Claude the employee workbook; the skill sorts employees and teams
into 상/중/하 and returns a short summary with follow-up directions.

Status: plan agreed on 2026-12-07. No code changes have been made for it yet.
The current `hr-risk` skill (v0.1.0) is the starting point and is revised by the
work items in section 9.

## Contents

1. Goal and scope
2. Decisions
3. Analysis procedure
4. Input contract
5. Scoring and tiers
6. Output
7. Verification and definition of done
8. Access and privacy
9. Work items
10. Assumptions and open points

---

## 1. Goal and scope

- **User:** an HR staff member, once a month.
- **Input:** one HR workbook (`.xlsx`) with an as-of date.
- **Output:** 상/중/하 for each employee and each team, a summary in Korean,
  the change from last month, and supportive HR actions per main driver.
- **Not in scope:** dashboards and filtering (built separately as task 3),
  probabilities of leaving, any automated decision about a person.

## 2. Decisions

| # | Topic | Decision | Why |
|---|---|---|---|
| Q1 | Target | **Voluntary exit within 180 days** of the as-of date is the validation target. The 90-day rate is reported alongside. Contract ends and involuntary exits are not counted as risk; contracts ending within 90 days are listed separately | Sample: 46 of 186 voluntary exits within 180 days (24.7%) vs 22 within 90 days (11.8%). 22 events are too few to tell tiers apart reliably, and 180 days leaves time to act |
| Q2 | Input | **Fixed layout** of the HR sample workbook. Each monthly workbook is assumed to carry last month's exits | The current script already reads this layout. Exit records allow a monthly check of last month's tiers |
| Q3 | Tiers | **Calibrate, then fix.** In the first month, set score cut-offs so that 상 ≈ top 20% and 중 ≈ next 30%; keep those cut-offs in later months. Teams are classified by their share of 상 members; teams under 5 people are suppressed | A monthly report has to answer "is it worse than last month". Relative tiers keep 상 at 20% forever and hide trends |
| Q4 | Access | Individual list for **HR only**; team leaders get team summaries. Survey answers only as team averages. Age, sex and marital status are **not used** in scoring | Earlier decision D1 (organisation view by default, individual view HR only). Research: managers who learn who is flagged can stop investing in them |
| Q5 | Output and done | **Markdown summary + individual CSV.** Done when the criteria in section 7 hold. The existing `hr-risk` skill is **revised**, not duplicated | One script to maintain. v0.1.0 already reaches 45.7% in 상 vs 24.7% overall (180 days) |

## 3. Analysis procedure

Each step lists what it does, what it produces, and what must be true before
moving on. A failed check sends the run back to the step named.

### Step 1. Define the question

- Target: voluntary exit (`left_type = 자발적`) within 180 days after the as-of
  date; secondary: within 90 days.
- Population: employees in `v_employees_current` on the as-of date
  (`재직` and `휴직`).
- Unit of output: employee and team (`org_unit_name`), with division totals.
- Done when: the as-of date is read from the workbook and is a single date.

### Step 2. Understand the data

Read only the sheets in section 4. For each, check and report:

| Check | Known result on the sample (as-of 2026-04-30) |
|---|---|
| Records dated after the as-of date | 532 attendance rows (to 2026-07), 161 reviews finalized after it |
| Duplicates per key (employee, month / cycle) | Not yet checked |
| Missing values in scored fields | No employee without a pay band |
| Impossible orders | 34 pay records start before the hire date; 412 of 842 leave requests were filed after the leave started (from the spec draft) |
| Fields with no contrast | All 35 promotion reviews are `보류`; none promoted |

- Done when every check has a count in `data_quality`. A missing sheet or
  column stops the run (exit code 2) and names what is missing.

### Step 3. Form and test hypotheses

Each hypothesis is tested on the sample against the 180-day target, using
data on or before the as-of date only. A hypothesis enters the scorecard only
if its exit rate differs in the expected direction and the reason is
explainable to HR.

| Hypothesis | Measure (≤ as-of) | Status |
|---|---|---|
| Rising overtime | Overtime in the last 3 months vs the 9 months before | **To test** (not in v0.1.0) |
| Recent rating change | Latest finalized rating lower than the previous | In v0.1.0 |
| Self vs final rating gap | Self score ≥ final rating + 1 | In v0.1.0 |
| Tenure | Tenure band | **To test.** Spec draft found exit rates not monotone in tenure (8y+ 35.9%, 5–8y 12.5%), so it is likely a context tag rather than a points rule |
| Pay below band | Base pay ÷ band midpoint < 0.97 / 0.92 | In v0.1.0 |
| Pay stagnation | ≥ 12 months since last pay change | In v0.1.0 |
| Lateness and absence | Late ≥ 5 / ≥ 7, absent ≥ 1 in 12 months | In v0.1.0 |
| Low development | Training ≤ 8 hours in 12 months | In v0.1.0 |
| Promotion held | Promotion review `보류` | In v0.1.0, weak: no promoted cases to compare |

- Done when each hypothesis has a recorded result (rate per group with counts)
  and a keep / drop / context-only verdict.

### Step 4. Verify

- **Leakage:** a test proves records after the as-of date change nothing.
- **Counterexamples:** list 하 employees who left and 상 employees who stayed;
  read their drivers and note what the scorecard cannot see.
- **Validity:** exit rate per tier against `퇴사라벨` (section 7 thresholds),
  compared with single-signal baselines (lateness only, pay only) so the
  scorecard is not judged only against a weak strawman.
- **Fairness audit (audit only):** 상 share by age band and sex, read in a
  separate pass with groups ≥ 5, reported as counts with the ratio. These
  attributes never enter the score.
- **Limits:** thresholds were set on the sample; one workbook of 186 people;
  external factors (market pay, offers, life events) are invisible.
- Done when all five are in the run record and the section 7 criteria pass.

### Step 5. Connect to action

- Group 상 employees by their main drivers; give one supportive action per
  group from `references/actions.md` (pay review, career conversation, feedback
  calibration, workload check, development offer) with its evidence strength.
- Size the first round to what HR can do in a month and say how many people
  it covers.
- Never suggest withholding work, promotion or training because of a tier.

### Step 6. Reuse

- The skill (`SKILL.md`) holds the procedure and report template; the script
  holds every rule and number; `references/` holds rules, actions and the input
  contract. Together they are the standard manual.
- Each monthly run saves its summary under `out/hr-risk/<as-of>/` so the next
  month can compare and back-check.

## 4. Input contract

Fixed layout of the HR sample workbook. Sheets and columns read:

| Sheet | Columns |
|---|---|
| `v_employees_current` | `employee_id`, `as_of`, `division_name`, `org_unit_name`, `job_family`, `grade_level`, `employment_type`, `employment_status`, `hire_date`, `contract_end_date` |
| `v_attendance_monthly` | `employee_id`, `pay_month`, `late_count`, `absent_days`, `overtime_hours` |
| `hr_performance_reviews` | `employee_id`, `cycle_id`, `status`, `self_score`, `final_rating`, `finalized_at` |
| `hr_promotion_reviews` | `employee_id`, `result`, `decided_at` |
| `hr_compensation_history` | `employee_id`, `effective_from`, `effective_to`, `base_annual_krw10k`, `band_min_krw10k`, `band_max_krw10k` |
| `hr_training_enrollments` | `employee_id`, `status`, `completed_at`, `hours` |
| `퇴사라벨` (validation only) | `employee_id`, `left_date`, `left_type` |
| `hr_survey_*` (team averages only) | survey, question, response and answer keys |

`overtime_hours` and `contract_end_date` are new compared with v0.1.0.

## 5. Scoring and tiers

- **Score:** points per rule, as in `references/scoring-rules.md`, plus any
  rule that passes step 3.
- **Calibration month:** cut-offs are the lowest scores that put about 20% in 상
  and 50% in 상+중; ties go to the higher tier. Saved to
  `out/hr-risk/calibration.json` with the date and scorecard version.
- **Later months:** the saved cut-offs are applied as they are. Tier sizes can
  move, and that movement is the trend.
- **Recalibration:** only when the scorecard version changes, or when HR asks.
  The report states which calibration it used.
- **Team tier:** share of 상 members compared with the company share. 상 when
  the team share is at least 1.5× the company share and the team has at least
  2 people in 상; 하 when at most 0.5×; otherwise 중. Teams under 5 people are
  shown as suppressed.

## 6. Output

**Markdown summary (in the conversation, Korean):**

1. 요약 — as-of date, headcount, 상/중/하 counts and shares, calibration used
2. 지난달 대비 — change in tier counts; last month's 상 that left (when exit
   records are present)
3. 조직별 현황 — teams by tier with n; suppressed teams named as suppressed
4. 주요 요인 — most common drivers in 상 vs 하
5. 권장 조치 — one action per driver group, evidence strength, people covered
6. 계약 만료 예정 — contracts ending within 90 days, as a separate list count
7. 해석할 때 주의할 점 — ranking not probability, limits, data quality notes

**Files (in `out/hr-risk/<as-of>/`, ignored by git):**

- `hr_risk_individual.csv` — employee_id, team, tier, score, drivers. No names.
- `hr_risk_summary.json` — aggregates only; the model reads this file and
  nothing else.

## 7. Verification and definition of done

The revision is done when all of these hold on the sample workbook:

| # | Criterion | Check |
|---|---|---|
| 1 | 상 180-day voluntary exit rate ≥ 1.5 × overall rate | Label check script |
| 2 | Exit rates fall in order 상 > 중 > 하 (180 days) | Same |
| 3 | Records after the as-of date change no score | Unit test |
| 4 | Name and protected attributes are never read by the scoring path | Unit test on the columns read |
| 5 | Calibration is saved once and reused in a second run | Unit test with two as-of dates |
| 6 | Groups under 5 are suppressed in every summary table | Unit test |
| 7 | The three eval cases pass with the skill, compared with a run without it | `evals/` |

v0.1.0 already meets criterion 1 (45.7% vs 24.7%, 1.85×) and 2, but on the same
workbook its thresholds were chosen from, so criterion 1 is re-checked after
every scorecard change.

## 8. Access and privacy

- The model never sees names, the workbook, or the individual CSV in full. For a
  question about one person it reads that row only, by `employee_id`.
- Individual results are for HR. Team leaders receive the team summary.
- Survey answers are used only as team averages with n ≥ 5.
- Age, sex, marital status, nationality and residence are read only by the
  fairness audit in step 4, never by scoring.
- Everything runs locally; no network calls.

## 9. Work items

1. Add `overtime_hours` and `contract_end_date` to the input contract.
2. Test the overtime and tenure hypotheses (step 3); add rules that pass.
3. Replace relative tiers with calibrate-then-fix (section 5).
4. Add team tiers (section 5).
5. Save each run under `out/hr-risk/<as-of>/`; add the month-over-month section
   and the back-check of last month's 상.
6. Add the contract-ending list.
7. Add the fairness audit pass and the counterexample listing.
8. Update `SKILL.md` report template, `references/`, tests and evals.
9. Run the section 7 checks and record results in `references/scoring-rules.md`.

## 10. Assumptions and open points

These were set as defaults in this plan, not asked separately. Change them here
before work item 3 starts.

- Team tier thresholds (1.5× / 0.5×, at least 2 in 상).
- Recalibration only on a scorecard change or HR request.
- Overtime is measured as last 3 months vs the 9 months before.
- The sample workbook has a single as-of date, so criterion 5 and the monthly
  back-check are tested with synthetic workbooks, not with a second real month.
- Duplicate checks (step 2) have not been run yet.
