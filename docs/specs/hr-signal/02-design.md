# hr-signal: Design

| Item | Value |
|---|---|
| Status | Agreed on 2026-12-12; updated to the implementation of steps 1 to 6 |
| Basis | `00-decisions.md` (D-01 to D-31), `01-requirements.md` (R-01 to R-16, C-01 to C-09) |
| Answer key | Rebuilt from the decisions in the development workspace (`rebuild-1/answer_key.py`); it reproduces every figure of the lost draft (section 6) |

## 1. Flow

A run has four stages. The model never opens the workbook or `private/` (R-01).

1. **Schema view.** `preprocess.py schema --input <workbook>` prints sheet names, column names and value kinds
   (date, number, text with its distinct values when there are 20 or fewer) for non-identifying columns only.
   Identifying columns are listed by name with no values.
2. **Column mapping.** The model writes `mapping.json`, which maps each field of the table schema (section 3)
   to a sheet and column. `preprocess.py apply --input <workbook> --mapping mapping.json --out <root>` checks
   the mapping against the schema (exists, value kind matches, no identifying column mapped to a non-key
   field), drops rows dated after the reference date, replaces employee numbers with pseudonyms, and writes
   the tables. A scoring field left unmapped is recorded in `tables/manifest.json` and the run goes on (D-09).
3. **Computation.** The model reads `references/indicators.md` and the tables, writes its own `calc.py`, and runs it
   to write `calc.csv`. Then
   `verify.py --run <run folder>` recomputes the same file and lists every differing cell. The model fixes
   `calc.py` and runs `verify.py` again until it reports none (D-19). Decimal comparisons use exact arithmetic: with
   floats one person's overtime increase of exactly 2.0 hours came out as 1.9999999999999991 and changed 상 from 10 to 9.
4. **Report.** The model writes `report.md` from `references/report-template.md`, taking every number from
   `summary.json`, which `verify.py` writes. `verify.py --run <run folder> --report` checks that each number in
   the report appears in the summary and that no identifier appears in any output.

Scripts move and check values. They never compare a value with an indicator threshold to produce a grade
(D-01); the only comparison they make on their own is the reference-date cut-off in stage 2.

## 2. Plugin layout

```
plugins/hr-signal/
  .claude-plugin/plugin.json
  README.md
  skills/find-attrition-signals/
    SKILL.md                    under 500 lines (C-08)
    references/indicators.md    the settings document (D-19)
    references/input-schema.md  the table schema and mapping fields
    references/report-template.md
    scripts/preprocess.py       standard library only
    scripts/verify.py           standard library only
  skills/make-signal-dashboard/
    SKILL.md
    scripts/make_dashboard.py   standard library only; reads calc.csv and summary.json
  evals/find-attrition-signals/ cases and graders
  evals/make-signal-dashboard/  cases and graders
  evals/fixtures/synthetic/hr_fixture_2026-04-30.xlsx
  tests/                        unit tests of the three scripts
```

The plugin references no `../` path (AGENTS.md rule 7) and writes nothing inside its folder (rule 8).

## 3. Run folder and tables

```
<out>/<reference date>/
  mapping.json                written by the model; apply keeps a copy here
  tables/manifest.json        reference date, mapped and unmapped fields, rows cut per sheet
  tables/people.csv           pid, division, team, hire_date, employment_status, contract_end_date
  tables/reviews.csv          pid, cycle, status, final_rating, finalized_at
  tables/promotion_actions.csv  pid, effective_date
  tables/promotion_reviews.csv  pid, result, decided_at
  tables/pay.csv              pid, effective_from, effective_to, base, band_min, band_max
  tables/overtime.csv         pid, month, overtime_hours, absent_days
  tables/raises.csv           pid, effective_from, change_pct
  tables/exits.csv            pid, left_180d, left_type    (only when the workbook has exit records)
  calc.py                     written by the model; computes calc.csv
  calc.csv                    written by the model, checked by verify.py
  verify.txt                  verify.py's last output
  summary.json                written by verify.py: figures for the report and the dashboard, "verified", calc.csv hash
  report.md                   written by the model
  dashboard_share.html        written by make_dashboard.py; team counts only
  private/dashboard_hr.html   written by make_dashboard.py; person rows by pseudonym
  private/id_map.csv          pid, employee number; read by no one but HR
```

Dates are ISO `YYYY-MM-DD`; months are `YYYY-MM`. Rows sort by `pid`, then date. Pseudonyms (`P-001`...) are
assigned in the order of a hash of the workbook's bytes and the employee number (D-22), so two runs on the same
workbook give the same tables byte for byte (C-01) and a new month gives new pseudonyms.

`calc.csv` has one row per person, columns in this order:

| Column | Values |
|---|---|
| `pid`, `team` | from `people.csv` |
| `scope` | `대상` or `대상 아님` (R-13) |
| `rating`, `growth`, `pay`, `workload` | `1` fired, `0` not fired, `NA` not applicable, `LOST` too many blanks |
| `judged`, `fired` | counts over the four dimensions |
| `risk_grade` | the grade from the four dimensions alone, before D-23 |
| `grade` | `상`, `중`, `하`, `미정`, or empty for `대상 아님`; `risk_grade` lifted to 중 when `보상 점검 대상` |
| `labels` | `보상 점검 대상`, `근태 확인`, both joined by `;`, or empty |

## 4. Settings document (`references/indicators.md`)

One table, one row per indicator; `verify.py` holds the same values as constants, and a unit test parses the
table and fails if they differ.

| Indicator | Dimension | Rule | Not applicable when |
|---|---|---|---|
| Rating drop | rating | Of the finalized reviews (`status`=확정, `finalized_at` <= reference date), ordered by cycle, the second last minus the last >= 1 grade (S=5 ... D=1) | fewer than two such reviews |
| Promotion held | growth | a review with `result`=보류 decided within the 12 months before the reference date (D-28) | never |
| Promotion stagnation | growth | whole months from the last promotion, or from the hire date if none, to the reference date >= 25 | never |
| Pay position | pay | in the pay row in force on the reference date (`effective_from` <= date, `effective_to` empty or >= date): base / ((band_min + band_max) / 2) < 0.95 | no row in force |
| Overtime increase | workload | mean overtime of the reference month and the 2 before, minus the mean of the 6 before, >= 2.0 hours, and the increase >= 30% of the earlier mean (or the earlier mean is 0) | no month in either window |

Growth fires when either of its indicators fires. Early tenure is shown in the report, not scored (D-03).

A dimension is `LOST` (D-30) when the person was employed through its whole window but fewer than half of the
expected values exist: rating, fewer than 2 finalized reviews over 2 or more completed cycles since hire; pay, no
row in force; workload, fewer than 2 of the 3 recent months or fewer than 3 of the 6 earlier months.

Labels (not dimensions):

| Label | Rule | Effect on the grade |
|---|---|---|
| 보상 점검 대상 | latest finalized rating A or S, and the latest non-blank raise below 3% (D-26) | lifts 하 to 중 (D-23) |
| 근태 확인 | absent on 1 day or more in the reference month and the 5 months before (D-24) | none |

Scope (R-13): `대상 아님` when `employment_status` is 휴직 on the reference date, or `contract_end_date` is after
the reference date and within 90 days of it.

Grades (D-07, D-12): over the judged dimensions, 상 when fired / judged >= 3/4, 중 when fired >= 1, 하 when
none. 미정 when a dimension is `LOST`. 상 is capped at 10% of the people in scope; people over the cap become 중,
in the order of D-29 (fired / judged, then dimensions fired, then pseudonym).

## 5. verify.py

| Call | Does | Exit code |
|---|---|---|
| `verify.py --run <run>` | recomputes `calc.csv` from the tables; prints `pid column expected got` per difference, then writes its output to `verify.txt` and the figures (grade counts, lift, recall, share flagged, indicator shares) to `summary.json` | 0 none, 5 differences, 2 bad input |
| `verify.py --run <run> --report` | the above, then checks that every number in `report.md` is in the summary and that no employee number or name from `private/id_map.csv` appears in any file outside `private/` | 0, 5 report mismatch, 4 identifier found |

The check (R-09): voluntary leavers are `left_180d`=1 with `left_type`=자발적; people who left for other reasons
and people `대상 아님` are left out. Lift = leave rate of 상 / overall leave rate; recall = leavers in 상 or 중 /
leavers; share flagged = 상 + 중 / evaluated.

## 6. Report template

Sections, in this order. Results are told from the leavers' side first (R-09).

1. Data: reference date, people in scope, `대상 아님` count (no reasons), rows cut, unmapped fields, and why
   there are no grades if a scoring field is unmapped (D-09).
2. Grades: counts of 상/중/하/미정, and per team.
3. Indicators: per indicator, share caught and where the threshold sits in the distribution; a warning when the
   share moved by 5 percentage points or more from the previous run (D-13, D-31).
4. Check: "N voluntary leavers, M in 상 or 중", lift, recall, share flagged.
5. Counterexamples: leavers graded 하 (count; pseudonyms are in `calc.csv`), stayers graded 상.
6. Cap: whether the people flagged by the risk rules exceed 50% of evaluated people (D-17, D-25); people lifted by
   `보상 점검 대상` alone are counted on a separate line. Label counts for both labels.
7. Limits: thresholds chosen on one synthetic company; scores are an order, not a probability.

## 7. Dashboard (`make-signal-dashboard`)

`make_dashboard.py --run <run folder>` reads `calc.csv` and `summary.json` and refuses to run when `verify.txt` reports
differences, `summary.json` is not verified, or `calc.csv` changed after `verify.py` ran (its hash). It writes two single-file HTML pages with no network access:

| File | Who sees it | Contents |
|---|---|---|
| `private/dashboard_hr.html` | HR only | Summary line; person rows (pseudonym, team, grade, the four dimensions, labels) with filters by grade, team and label that only show or hide rows |
| `dashboard_share.html` | may leave HR | Summary line; per team: people in scope, 상/중/하/미정, number with `보상 점검 대상`, number with `근태 확인`. No person rows, no pseudonyms |

The script checks before writing that the shared page holds no pseudonym and that every count equals `calc.csv`
(C-09). Filters never recompute a grade or a label.

## 8. Figures on the fixture

| | Without D-20 (the draft) | With D-20 | With D-20 to D-31 (this design) |
|---|---|---|---|
| Graded | 186: 상 12 / 중 85 / 하 89 | 177: 상 10 / 중 82 / 하 85 (9 `대상 아님`) | 177: 상 10 / 중 88 / 하 79 / 미정 0 |
| Evaluated, voluntary leavers | 174, 46 (26.4%) | 165, 44 (26.7%) | 165, 44 (26.7%) |
| 상 among evaluated | 11, 7 leavers, lift 2.41 | 9, 5 leavers, lift 2.08 | the same |
| Recall of 상+중 | 33/46 = 71.7% | 31/44 = 70.5% | 33/44 = 75.0% |
| Share flagged by the risk rules | 89/174 = 51.1% | 84/165 = 50.9% | 84/165 = 50.9%, plus 6 lifted by `보상 점검 대상` |
| Labels | - | - | `보상 점검 대상` 14 (13 evaluated, 5 leavers); `근태 확인` 41 (14 leavers); both 5 |

The four rule details not written in the decisions were fixed by matching the relative risks in D-03 and the
grade counts: never promoted counts from the hire date, the pay row is the one in force, and one month in each
overtime window is enough (each tested alternative changed that dimension's relative risk); fewer than two
reviews is not applicable. The last column comes from `rebuild-1/final.py`.

## 9. Open details

None. The details left open in the first draft were decided in D-28 to D-31.
