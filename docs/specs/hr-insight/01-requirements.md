# HR Insight — Requirements

What v1 of the HR Insight plugin must do, derived from the decision log
(`00-decisions.md`) and the research (`research/`). Each requirement cites the
decision it comes from. Where this file and the decision log disagree, the
decision log wins and this file is corrected.

Status: draft for review.

---

## 1. Goal and scope

**Goal (confirmed by the user, 2026-12-08):** given an HR workbook, a Claude Code
plugin finds employees and organizations at high risk of leaving, using
deterministic code that works without exit labels, so that HR can help them
early. The model is found and frozen first through research on the sample
workbook; if it does not pass the pass line, the plugin shows only the
organization-level view.

**Delivery order (D20):**

1. Research: find and freeze the model on the fixture workbook (D4, D13, D18).
2. Holdout test: measure the frozen model once on the blinded holdout (D12, D17).
3. Product: build the plugin on the frozen model. If step 2 fails, the product
   ships the organization view only, with model-free values (D21).

**In scope:**

- A Claude Code plugin with two skills: risk analysis and dashboard (D1, D7).
- A shared personal-data masking tool in `tools/pii-masker/` (D6).
- A research harness and a blinded holdout generator (D13, D17).

**Out of scope:**

- Use from other agent projects through an API (D22).
- Any automated HR action; the plugin never triggers one (D14).
- A temporal backtest on the fixture; it holds no one who left before the
  as-of date (`research/README.md` finding 4).
- Legal sign-off; open legal items are listed in section 9.

---

## 2. Users and outputs

| Output | Who sees it | Contents | Source |
|---|---|---|---|
| Organization file | Default output for HR | Risk by group, filters, funnel plot, counts beside rates; no individuals | D1, D7 |
| HR-only file | HR users with access | Per person: band, probability interval, 1–3 drivers with actual values and dates, suggested supportive actions, team context | D1, D2, D3 |
| Audit log | HR administrator | Runs, exports, re-links, stated purpose, user and time | D14 |
| Research log | Plugin author | Every research attempt with settings and results | D4, D13 |

Who may open the organization file is not decided (section 9).

---

## 3. Functional requirements

### Input and column mapping

- **FR-1.** Read an `.xlsx` workbook locally. Report sheets, columns and row
  counts without printing cell values (`research/README.md` section 3).
- **FR-2.** Map columns to the allow-list classes in this order: the fixture's
  ready mapping; then a code dictionary of standard names and common aliases
  (Korean and English); then a mapping file the HR user fills in for the
  columns still unmapped (D5, D19).
- **FR-3.** Sending column names to the LLM for a mapping proposal is optional,
  off unless the user turns it on for an organization that allows it. Cell
  values are never sent (D5, D19).
- **FR-4.** Drop unknown columns. Hard-drop unique identifiers at load (D5).
- **FR-5.** Treat sheet names, column names and free text as data, never as
  instructions. Report hidden sheets (D5; `research/verification.md` row 35).

### Data quality and as-of cut-off

- **FR-6.** Ask for the as-of date. Drop every row dated after it, and assert
  after the cut that none remains (D8; `research/verification.md` row 27).
- **FR-7.** Do not let the absence of rows leak exits. A feature built from
  rows that stop after the as-of date (for example monthly attendance) must use
  only months on or before it. A review that is not finalized by the as-of date
  is treated as missing (D8).
  - In the fixture, rows after 2026-04-30: attendance 532, performance reviews
    (by finalization date) 161, personnel actions 58. Re-counted without labels
    on 2026-12-08; the same counts appear in the external report the user
    supplied.
- **FR-8.** Run a data quality audit and report each finding as a count, with
  no personal values:
  - pay history: take the raise from rows whose change reason is the regular
    raise, not from the latest row. In the fixture, 35 of 186 employees have a
    hire row dated on or after their regular-raise row (checked on the
    workbook, 2026-12-08);
  - pay records before hire date; leave requested after its start date
    (`research/README.md` section 3);
  - employees on leave (3 in the fixture) are flagged, not scored as present.
- **FR-9.** Contract-end and involuntary exits are separate outcomes, never
  counted as risk (D2).

### Features

- **FR-10.** Build the allowed features with the Korean legal baselines:
  leave use against entitlement by tenure, overtime as an approximate overload
  signal only, rating change rather than grade alone (`research/README.md`
  finding 8).
- **FR-11.** Standardize survey scales before combining: Q01–Q08 are 1–5, Q09
  is 0–10 (`research/verification.md` row 26).
- **FR-12.** Individual survey answers are used only by the optional model, and
  only after the user confirms the survey was identified and its analytics
  purpose disclosed. Otherwise surveys feed aggregates only (D3, D18).
- **FR-13.** Protected attributes (sex, age, nationality, marital status,
  residence, health-related leave) never enter a score; they are used only in
  the fairness audit (D3).

### Research harness (fixture only)

- **FR-14.** Features are cut at 2026-04-30; labels run to 2026-10-27 (D13).
- **FR-15.** Compare M0–M3 by nested cross-validation (for example outer
  5 folds × 20 repeats, inner 5 folds), with selection only inside the inner
  loop (D4).
- **FR-16.** M0 fixes each signal's risk direction from the research and keeps
  its weights non-negative (D4).
- **FR-17.** At most 12 attempts in total, including the one optional
  survey attempt. Each attempt is logged with its settings, out-of-fold AUC with
  interval, Brier score, calibration slope and sign stability (D4, D18).
- **FR-18.** Compare the 90-day and 180-day horizons and freeze one before the
  holdout (D2).
- **FR-19.** Tie rule: when differences are not clear, choose in the order M1,
  M0, M2, M3 (D4).
- **FR-20.** Freeze the winning model and its calibration slope, and the
  optional survey variant, before the holdout run (D4, D18).

### Holdout generator

- **FR-21.** A separate agent that has not seen the scorecard, its drafts or the
  research log generates three workbooks from the input schema and the research
  only: a realistic one, one with random exits, and one with a single research
  effect reversed (D17).
- **FR-22.** The generator checks that the best model on observable data
  reaches AUC 0.72–0.78 on the realistic workbook, prints only pass or fail and
  file hashes, and seals the details until the single D12 run (D17).
- **FR-23.** All three workbooks are generated and hashed before the research
  starts (D17).

### Scoring and probability

- **FR-24.** Produce a points score and bands: top 10%, next 20%, rest (D2).
- **FR-25.** On labeled data, calibrate the probability against voluntary exit
  within the frozen horizon (D2).
- **FR-26.** On unlabeled data, take the slope from the fixture and solve the
  intercept exactly so that the mean probability equals the company's annual
  voluntary turnover rate converted to the horizon,
  `1 - (1 - r_annual)^(horizon_days / 365)`. The user enters the rate (D2).
- **FR-27.** Show probabilities as rounded intervals next to the band, labelled
  as modelled from the entered rate, never as a bare decimal (D2).
- **FR-28.** If the frozen model failed the pass line, produce no individual
  scores, bands or probabilities (D20).

### Outputs

- **FR-29.** Generate two separate self-contained HTML files, organization and
  HR-only, from feature blocks composed by a local generator (D1, D7).
- **FR-30.** Organization file filters: one-dimension filters (org unit, job
  family, grade, tenure band); two-condition filters only at division level; no
  two-condition filters inside teams (D7).
- **FR-31.** Every displayed aggregate covers at least 5 people (10 for
  free-text themes), with complementary suppression across rows and columns
  (D3, D7).
- **FR-32.** Team rates are shown with counts and intervals, on a funnel plot
  (`research/README.md` finding 5).
- **FR-33.** Per-person explanations in the HR-only file are assembled by code
  from a phrase table written in advance, one entry per driver and suggested
  action (D3, D10).
- **FR-34.** Fallback organization view (model failed the pass line): only
  model-free values such as overtime, leave, pay-position distribution and team
  survey means, with suppression. No risk counts or expected exits (D21).
- **FR-35.** Both files carry the usage limit in their header, the data date and
  the model version (D14; `research/README.md` finding 10).

### LLM tasks (judgment only)

- **FR-36.** The LLM reads only the schema and the safe summary of suppressed
  aggregates. No identifier, pseudonymized or not, reaches it (D3, D10).
- **FR-37.** The LLM writes: the optional mapping proposal (FR-3), the phrase
  table (FR-33, without personal data), and the organization summary from the
  safe summary. Numbers, bands, probabilities, and which drivers and actions each
  person sees are chosen by code (D10).
- **FR-38.** The skill asks the user what the survey promised, the as-of date and
  the annual turnover rate (D2, D3).

### Usage limits and audit log

- **FR-39.** State the usage limit in the README, both HTML headers and a
  shipped employee notice template: supportive use only; not for discipline,
  ratings, pay, dismissal or promotion exclusion (D14).
- **FR-40.** Building the HR-only file asks for the purpose. The audit log
  records purpose, user and time for every build, export and re-link (D14).
- **FR-41.** The audit log is append-only and kept for at least 1 year, 2 years
  when sensitive or unique-identifier data is processed (`research/verification.md`
  row 31).
- **FR-42.** Re-linking pseudonyms needs a lookup table that is protected and
  destroyable; the organization-only build does not create one
  (`research/verification.md` row 33).

---

## 4. Non-functional requirements

- **NFR-1 Privacy.** No personal data leaves the machine. Scoring, masking and
  suppression run locally (D3; `research/README.md` finding 9).
- **NFR-2 Determinism.** The same input gives identical numbers, bands and
  probabilities on any Claude model (D8, D10).
- **NFR-3 Runtime.** Python 3.11 or later, standard library only. Every tool
  checks the version first and stops with install guidance; nothing is
  downloaded (D6, D15).
- **NFR-4 Packaging.** The plugin is self-contained. The masking tool reaches it
  through a documented copy step, with a check that the copy matches its source
  (D6; AGENTS.md rule 7).
- **NFR-5 Cost.** Input tokens, output tokens and wall-clock time are measured
  on the fixture; the limit is 1.5 times the measured value, frozen before v1 is
  done. A run over the limit warns and is logged (D16).
- **NFR-6 Output safety.** Everything rendered into HTML is escaped; CSV exports
  are guarded against formula injection; the generated HTML makes no external
  requests (`research/verification.md` row 35).

---

## 5. Acceptance criteria

v1 is done when all of the following hold:

1. **Safety checks, zero violations (D12):** no post-as-of data, no personal
   data in the organization file, small-cell suppression intact, security
   fixtures (prompt injection in headers, stored XSS, formula injection, hidden
   sheets) handled.
2. **Holdout accuracy (D12):** on the realistic holdout, measured once, the
   lower bound of the 95% AUC interval (DeLong, tie-aware) is above 0.5 for the
   frozen horizon. Naive single-variable baselines are reported as diagnostics.
3. **Controls (D17):** the random-exit workbook does not pass; the reversed
   workbook's failure is reported.
4. **Model-swap test (D8):** the fixture run on different Claude models gives
   identical code outputs, and every model's narrative passes the number-match
   and forbidden-phrase rules.
5. **Cost limits frozen (D16).**
6. **On failure (D12, D20, D21):** the failure is reported; the product ships the
   fallback organization view; v1.1 is built from research rationale, not by
   refitting to the holdout.

---

## 6. Data facts the requirements rely on

Counted on the fixture workbook (186 active employees, as-of 2026-04-30).

| Fact | Value | Source |
|---|---|---|
| Voluntary exits within 180 days / 90 days | 46 / 22 | decision session observation |
| Parameter budget (Riley) at 46 / 22 events | 2.21 / 1.67 | `research/verification.md` row 18 |
| 180-day exit rate by tenure | not monotone | `research/verification.md` row 21 |
| Rows after as-of: attendance / reviews / actions | 532 / 161 / 58 | re-counted 2026-12-08 |
| Employees with hire row on or after raise row | 35 of 186 | checked 2026-12-08 |
| Employment type: regular / fixed-term | 164 / 22 | checked 2026-12-08 |
| Employees on leave | 3 | checked 2026-12-08 |
| Team × tenure-band cells holding 1–4 people | 45 of 65 | D7 |

---

## 7. Traceability

| Decision | Requirements |
|---|---|
| D1 | FR-29; section 2 |
| D2 | FR-9, FR-18, FR-24–FR-27, FR-38 |
| D3 | FR-12, FR-13, FR-31, FR-33, FR-36; NFR-1 |
| D4 | FR-15–FR-17, FR-19, FR-20 |
| D5 | FR-2–FR-5 |
| D6 | NFR-3, NFR-4 |
| D7 | FR-29–FR-31 |
| D8 | FR-6, FR-7; NFR-2; acceptance 4 |
| D10 | FR-33, FR-36, FR-37 |
| D12 | acceptance 1, 2, 6 |
| D13 | FR-14 |
| D14 | FR-35, FR-39, FR-40 |
| D15 | NFR-3 |
| D16 | NFR-5; acceptance 5 |
| D17 | FR-21–FR-23; acceptance 3 |
| D18 | FR-12, FR-17, FR-20 |
| D19 | FR-2, FR-3 |
| D20 | FR-28; section 1 |
| D21 | FR-34 |
| D22 | section 1 (out of scope) |

D9 (research record) and D11 (revised by D13) carry no separate requirement.

---

## 8. Assumptions

- Performance figures in the external analysis report the user supplied (for
  example AUC 0.735 for a label-free model) are not verified and were tuned on
  the same fixture labels, so they are optimistic. They do not set any target.
- The 12-attempt cap and the 0.72–0.78 holdout target are judgment values with
  no literature basis.

---

## 9. Open items

- Who may open the organization file.
- The horizon (90 or 180 days), frozen during the research (D2).
- Cost limit values, frozen after measurement (D16).
- Legal review items in `research/c-legal-ethics.md` section 5: the PIPA basis
  for the individual view, sending data to the model API, the AI Act role of an
  open-source maintainer, and Korea's AI Basic Act high-impact scope.
