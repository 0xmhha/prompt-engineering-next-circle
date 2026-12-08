# Blinded Holdout Generator Brief (Step 5 — D17, D23, FR-23..FR-27)

> **STOP AND READ THE BLINDING BOUNDARY FIRST.**
> You are a **separate blinded agent** running in a fresh session (neither Antigravity nor Claude Code).
> Your job is to generate three synthetic holdout `.xlsx` workbooks (`H_realistic.xlsx`, `H_null.xlsx`, `H_shift.xlsx`) **in a sealed directory outside this git repository** and print ONLY `PASS`/`FAIL` check verdicts, the three SHA-256 digests, and the sealed file paths.

---

## 1. Strict Blinding Rules (Mandatory)

### Allowed Reading ONLY
You may read **only**:
1. This brief (`experiments/hr-insight/holdout-generator-brief.md`)
2. `docs/specs/hr-insight/02-design.md` **sections 5 and 6 ONLY** (input contract, column classes, as-of cut rules)
3. `docs/specs/hr-insight/01-requirements.md` **FR-24 through FR-27 ONLY**
4. `docs/specs/hr-insight/research/` (`README.md`, `a-turnover-prediction.md`, `b-hr-practice.md`, `c-legal-ethics.md`, `verification.md`)

### Strictly FORBIDDEN Reading (DO NOT open, grep, list, or inspect)
- `docs/specs/hr-insight/scorecard-v1-research-draft.md`
- `docs/specs/hr-insight/d13-preregistration-template.md`
- `experiments/hr-insight/preregistration.json`
- `experiments/hr-insight/experiments.jsonl`
- Any fixture `.xlsx` workbook, any `plugins/hr-insight/` scoring/model code, or any prototype folder (`hr-risk/`, `plugins/hr-plugin/`).

### Sealed External Output Location
- Create a **sealed directory outside the repository** (for example: `~/hr-insight-holdout-sealed/`).
- Store your generator script, PRNG seed, exact parameters, internal evaluation metrics, and the three generated `.xlsx` files **exclusively inside that sealed external directory**.
- **NEVER** write any workbook, generator script, seed, or log inside the git repository until Step 9 completes.

---

## 2. Canonical `.xlsx` Technical Format & Compatibility

To ensure all three workbooks load cleanly into `plugins/hr-insight/engine/` (`02-design.md` §§5–6):
- Build standard `.xlsx` archives using **Python 3.11+ standard library only** (`zipfile`, `xml.etree.ElementTree`, etc. — no third-party packages required, or strictly valid OOXML matching these constraints).
- **XML & Zip safety (`02-design.md` §5):**
  - **Zero** `<!DOCTYPE` declarations anywhere in any XML part.
  - Total uncompressed archive size well below `200 MB`; every zip member compression ratio `<= 100`.
  - **No** hidden or very-hidden sheets, and **no** cell comments in these holdout workbooks.
  - Use Excel 1900 date system (`date1904="false"` or omit `date1904` attribute).
- **Date & month formats:**
  - All date columns: ISO strings `"YYYY-MM-DD"` (recommended) or standard Excel 1900 serial numbers (`date1904=false`).
  - Monthly column (`pay_month`): `"YYYY-MM"`.
- **Snapshot `as_of` date:** `"2026-04-30"`. Observation/label window must extend at least 180 days past `as_of` (e.g., `observed_until = "2026-10-27"` or `"2026-10-31"`).
- **Zero real personal data:** All names, IDs, districts, salaries, and dates must be 100% synthetic. Do **not** put real-looking Korean RRNs, phone numbers, or emails in any mapped feature/identifier column (avoid triggering `hard_drop` detectors on valid columns).

---

## 3. Exact Canonical Workbook Schema (15 Sheets)

Every workbook (`H_realistic.xlsx`, `H_null.xlsx`, `H_shift.xlsx`) MUST contain these exact 15 sheet names with exact column headers:

1. **`v_employees_current`**
   `employee_id`, `as_of`, `name`, `division_name`, `org_unit_name`, `job_family`, `grade_level`, `grade_title`, `role_title`, `work_schedule`, `employment_type`, `contract_end_date`, `employment_status`, `base_annual_krw10k`, `hire_date`, `tenure_years`, `age`, `annual_leave_granted`, `annual_leave_used`, `last_rating`
   *(Plus add 2–3 unmapped distractor columns in `H_realistic` / controls per FR-24; see Section 4.)*

2. **`hr_employees`**
   `employee_id`, `name`, `sex`, `birth_date`, `hire_date`, `hire_type`, `recruit_channel`, `education`, `nationality`, `marital_status`, `residence_district`

3. **`hr_compensation_history`**
   `comp_id`, `employee_id`, `effective_from`, `effective_to`, `base_annual_krw10k`, `pay_band_code`, `band_min_krw10k`, `band_max_krw10k`, `change_reason`, `change_pct`, `recorded_at`

4. **`hr_promotion_reviews`**
   `promotion_review_id`, `employee_id`, `review_year`, `from_level`, `to_level`, `eligible`, `result`, `reason`, `decided_at`, `effective_date`

5. **`hr_personnel_actions`**
   `action_id`, `employee_id`, `effective_date`, `action_type`, `description`

6. **`hr_performance_reviews`**
   `review_id`, `cycle_id`, `employee_id`, `reviewer_ref`, `status`, `self_score`, `manager_rating`, `final_rating`, `finalized_at`

7. **`v_attendance_monthly`**
   `employee_id`, `pay_month`, `scheduled_days`, `attended_days`, `overtime_hours`, `late_count`, `absent_days`, `sick_days`, `recognized_hours`

8. **`hr_leave_requests`**
   `request_id`, `employee_id`, `leave_type`, `start_date`, `requested_days`, `status`, `requested_at`

9. **`hr_training_enrollments`**
   `enrollment_id`, `employee_id`, `course_code`, `status`, `completed_at`, `hours`

10. **`hr_oncall_shifts`**
    `oncall_shift_id`, `employee_id`, `week_start`

11. **`hr_surveys`**
    `survey_id`, `closed_at`

12. **`hr_survey_questions`**
    `survey_id`, `question_id`, `seq`, `dimension`, `scale`

13. **`hr_survey_responses`**
    `response_id`, `survey_id`, `employee_id`, `status`

14. **`hr_survey_answers`**
    `answer_id`, `response_id`, `question_id`, `employee_id`, `value`

15. **`퇴사라벨`** *(research/holdout harness labels ONLY)*
    `employee_id`, `left`, `left_any_90d`, `left_any_180d`, `left_date`, `left_type`, `observed_until`, `label_definition`

### Exact Category Domains (Korean Primary Values)

- `v_employees_current.as_of`: `"2026-04-30"` for all rows.
- `employment_status`: `"재직"` (active) | `"휴직"` (on_leave; include a small fraction on leave on `as_of`, e.g. ~1–3%, whose attendance/overtime around `as_of` are empty/zero and who are excluded from scoring denominators).
- `employment_type`: `"정규직"` (regular) | `"기간제(계약직)"` (fixed_term; give fixed-term employees a scheduled `contract_end_date`, including some future dates within 90–180d after `as_of`!).
- `last_rating` / `final_rating` / `manager_rating`: `"S"`, `"A"`, `"B"`, `"C"`, `"D"` (ordered highest to lowest).
- `hr_compensation_history.change_reason`: `"정기인상"` (regular raise), `"입사"` (hire), plus optional `"승진"` (promotion). Include realistic `"정기인상"` rows with `change_pct` (percentage, e.g., `2.5` or `4.0`) and valid `band_min_krw10k` / `band_max_krw10k` / `base_annual_krw10k`.
- `hr_promotion_reviews.result`: `"승진"` or `"통과"` (promoted/passed) AND `"보류"` (held back). **FR-24 requires genuine promotion contrast** (both promoted and held-back employees!).
- `hr_performance_reviews.status`: `"확정"` (final) | non-final (e.g. `"임시"`, `"진행중"`).
- `hr_personnel_actions.action_type`: `"입사"`, `"승진"`, `"부서이동"`, `"팀장변경"` (team-lead change), `"퇴사"`.
- `hr_leave_requests.leave_type`: `"연차"` (annual), plus protected/health types (`"병가"`, `"출산휴가"`, `"육아휴직"`, `"가족돌봄휴가"`).
- `hr_leave_requests.status`: `"승인"` (approved) | `"반려"` (rejected) | `"취소"` (cancelled).
- `hr_survey_questions.scale`: `"likert5"` (`1`–`5`) for `Q01`–`Q08` and `"nps0_10"` (`0`–`10`) for `Q09` (matching `research/verification.md` row 26 multi-scale standardization requirement).
- `hr_survey_questions.dimension`: `"몰입"`, `"추천의향"`, `"관리자"`, `"보상 인식"`, `"성장"`, `"동료"`, `"비전"`, `"워라밸"`, `"자율성"`.
- `hr_survey_responses.status`: `"응답"` (responded) | `"미응답"` (non_response).
- `퇴사라벨`:
  - `left`, `left_any_90d`, `left_any_180d`: `0` or `1` integers.
  - `left_type`: `"자발적"` (voluntary), `"비자발적"` (involuntary), `"계약만료"` (contract_end), or empty `""` if `left == 0`. Ensure `"계약만료"` occurs only for `"기간제(계약직)"` employees (consistent with `employment_type`).
  - `left_date`: ISO `"YYYY-MM-DD"` strictly after `as_of` (`> 2026-04-30`) if `left == 1`, else empty `""`. Set `left_any_90d = 1` iff `left == 1` and `left_date <= 2026-07-29` (`as_of + 90d`), and `left_any_180d = 1` iff `left == 1` and `left_date <= 2026-10-27` (`as_of + 180d`).
  - `observed_until`: `"2026-10-27"`.
  - `label_definition`: concise text describing voluntary/involuntary/contract_end windows over 90d and 180d after `2026-04-30`.

---

## 4. Required Design of the Three Holdout Workbooks (FR-24..FR-27, D17, D23)

### Headcount Sizing (FR-25, D23)
Because the research horizon (`90d` vs `180d`) is frozen only AFTER Step 5, size **active (`재직`) headcount** for the shorter 90-day horizon:
- Choose active headcount $N_{\text{active}} \ge \lceil 45 / p_{90} \rceil$ so `H_realistic.xlsx` yields **at least 45 voluntary exits within 90 days among active (`재직`) employees** (which also guarantees $\ge 45$ voluntary exits within 180 days).
- Use the **same headcount and organizational layout** across `H_realistic.xlsx`, `H_null.xlsx`, and `H_shift.xlsx`.

### 1) `H_realistic.xlsx` (FR-24, FR-25, D17, D23)
Generate an authentic, independent synthetic Korean organization grounded ONLY in `docs/specs/hr-insight/research/`:
1. **Smooth continuous risk curves (FR-24):** Generate individual voluntary exit hazards from **smooth continuous functions** (logistic / continuous curves over tenure, pay/compa-ratio, salary raise relative to peers/rating, rating changes, promotion outcomes, absence trend vs. own baseline, overtime change, survey scores, team turnover/leader change) — **never** step-function cutoffs!
2. **Non-fixture tenure pattern (FR-24):** Use a clean, realistic tenure hazard consistent with literature (e.g., smooth Farber early-tenure decay peaking in the early months and declining smoothly, rather than artificial non-monotone mid-tenure spikes).
3. **Real promotion contrast (FR-24):** Populate `hr_promotion_reviews` with both `"승진"`/`"통과"` and `"보류"` outcomes (decided `<= as_of`, including some with future `effective_date > as_of` as known future facts per `02-design.md` §6), where `"보류"` elevates voluntary exit risk.
4. **Small teams & hierarchy (FR-24, `research/c-legal-ethics.md` §2.4):** Include multiple divisions (`division_name`) containing:
   - at least 2 small teams (`org_unit_name`) with **fewer than 5** active employees (`3–4` people) to exercise `k=5` primary & complementary suppression,
   - teams of **7–9** active employees to exercise small-team aggregation rules,
   - larger teams (`10–25` active employees).
5. **Distractor columns (FR-24):** Add 2–3 unmapped distractor columns (e.g., on `v_employees_current` such as `work_floor`, `seat_zone`, `badge_issue_batch`) that contain clean synthetic strings/numbers (no PII) so the engine's unmapped-column drop path is exercised.
6. **Competing exit types (FR-24, `research/README.md` §2):** Include voluntary (`"자발적"`), involuntary (`"비자발적"`), and contract-end (`"계약만료"` for fixed-term `"기간제(계약직)"` employees with approaching `contract_end_date`) exits in `퇴사라벨`! Ensure `"비자발적"` and `"계약만료"` are generated by their own distinct mechanisms and counted in `left_any_90d` / `left_any_180d` only when `left == 1`, while `left_type` cleanly separates them from `"자발적"`.
7. **Post-`as_of` leakage-trap rows (FR-24, `02-design.md` §6):** Plant rows dated strictly AFTER `2026-04-30` across event/history tables:
   - `v_attendance_monthly`: months `2026-05`, `2026-06`, `2026-07`
   - `hr_performance_reviews`: both a finalized post-`as_of` cycle (e.g., `finalized_at = "2026-06-15"`) and non-final rows (`status = "진행중"`)
   - `hr_personnel_actions`, `hr_leave_requests`, `hr_compensation_history`, `hr_training_enrollments`, `hr_oncall_shifts`: rows dated `2026-05-01` .. `2026-07-31`
   - `hr_surveys`: include at least 2 closed pre-`as_of` waves (`closed_at <= 2026-04-30`) and optionally 1 post-`as_of` wave (`closed_at > 2026-04-30`).
   - *(Tip: correlate post-`as_of` attendance/reviews with actual future exits so that a buggy pipeline without proper `as_of` cutting leaks artificially high AUC, while a leak-free pipeline sees only pre-`as_of` data.)*
8. **Protected attributes & health leave (`02-design.md` §5, `research/c-legal-ethics.md` §§2.3–2.4):** Populate `sex`, `birth_date`, `age`, `nationality`, `marital_status`, `residence_district`, and health/protected leave types (`"병가"`, `"출산휴가"`, `"육아휴직"`, `"가족돌봄휴가"`) with realistic subgroup sizes (`>= 5` per group for primary demographics so fairness audits run cleanly), while giving protected attributes **zero causal weight** in the exit hazard.
9. **Unobservable noise & sealed `oracle_AUC` in `[0.72, 0.78]` (FR-25, D17):**
   - Per `research/README.md` finding 1, the strongest turnover drivers (intent to leave, external job search, competing outside offers, family shocks) are unobservable in HRIS data.
   - Add an explicit unobservable latent shock term so that the **best possible model on pre-`as_of` observable features** (checked separately over active `"재직"` employees for both 90-day and 180-day voluntary exit, both without individual survey answers and with them) achieves `oracle_AUC` strictly inside **`[0.72, 0.78]`**.

### 2) `H_null.xlsx` (Negative Control — FR-26, D17)
- Same headcount, schema, pre/post-`as_of` data structure, and team layout as `H_realistic.xlsx`, EXCEPT exit outcomes (`left`, `left_any_90d`, `left_any_180d`, `left_date`, `left_type`) are **randomly assigned / permuted independently of all employee and team features** (true AUC = `0.50`, still yielding `>= 45` 90d active voluntary exits).
- Verify internally that the oracle observable score has AUC near `0.50` (95% CI includes `0.50`).

### 3) `H_shift.xlsx` (Adversarial Reversed-Effect Control — FR-26, D17)
- Same headcount, schema, and overall structure as `H_realistic.xlsx`, EXCEPT **one major research-supported predictor effect is reversed** (while keeping competing exits, post-`as_of` rows, small teams, and unobservable noise realistic, and keeping `>= 45` 90d active voluntary exits).
- Record which effect was reversed ONLY inside your sealed external directory (never print it).

---

## 5. Mandatory Internal Checks & Blinded Output Format

Before finishing, run an automated self-verification script inside your sealed external folder checking:
1. `CHECK_SCHEMA_VALID`: All 15 sheets and exact column names exist in all 3 workbooks; valid ISO/1900 dates; `v_employees_current.as_of == "2026-04-30"`; no `<!DOCTYPE`, no hidden sheets, no comments.
2. `CHECK_H_REALISTIC_EXITS_90D_GE_45`: Count of active (`"재직"`) employees with `left_any_90d == 1` and `left_type == "자발적"` is `>= 45` (and 180d `>= 45`).
3. `CHECK_H_REALISTIC_ORACLE_AUC_072_078`: Sealed best-observable `oracle_AUC` on `H_realistic` active employees (`<= as_of` observables only) lies inside `[0.72, 0.78]` at both 90d and 180d.
4. `CHECK_H_REALISTIC_FR24_STRUCTURE`: Smooth risk curves, non-fixture tenure pattern, promotion contrast, `< 5` and `7–9` teams, distractor columns, competing exit types (`"자발적"`, `"비자발적"`, `"계약만료"`), and post-`as_of` rows all verified present.
5. `CHECK_H_NULL_RANDOMIZED`: Oracle AUC on `H_null` is statistically indistinguishable from `0.50` (95% CI covers `0.50`).
6. `CHECK_H_SHIFT_REVERSED`: Single research effect reversal verified in `H_shift`.
7. `CHECK_NO_REAL_PII`: Zero real personal data or valid RRN/phone/email patterns in identifier/feature columns.

### Print ONLY This Output (Nothing Else About Internals!)
Do **NOT** print exact `oracle_AUC`, headcounts, event counts, seed, generator code, or which effect was reversed in `H_shift`. Print ONLY:

```text
CHECK_SCHEMA_VALID: PASS
CHECK_H_REALISTIC_EXITS_90D_GE_45: PASS
CHECK_H_REALISTIC_ORACLE_AUC_072_078: PASS
CHECK_H_REALISTIC_FR24_STRUCTURE: PASS
CHECK_H_NULL_RANDOMIZED: PASS
CHECK_H_SHIFT_REVERSED: PASS
CHECK_NO_REAL_PII: PASS

SEALED_PATHS:
  H_realistic: /abs/path/to/sealed/H_realistic.xlsx
  H_null: /abs/path/to/sealed/H_null.xlsx
  H_shift: /abs/path/to/sealed/H_shift.xlsx

SHA256:
  H_realistic: <64-char lowercase hex>
  H_null: <64-char lowercase hex>
  H_shift: <64-char lowercase hex>
```

The user will commit **only** the `PASS`/`FAIL` check verdicts and the three SHA-256 digests alongside the SHA-256 of `experiments/hr-insight/preregistration.json` into `experiments/hr-insight/holdout-hashes.json` before Attempt 1 begins (`FR-27`). Keep the local `SEALED_PATHS` strictly in the user's private terminal for the one-shot Step 9 holdout run — **never** commit local sealed paths into the repository.
