# hr-signal: Requirements

| Item | Value |
|---|---|
| Status | Agreed on 2026-12-12, written from `00-decisions.md` and `HANDOFF.md` |
| Next | `02-design.md` after this document is agreed |

## 1. Users

| User | What they do with it |
|---|---|
| HR staff member (main user) | Runs the skill once a month on the HR workbook in Claude Code on their own computer, reads the report, and picks people to interview |
| Developer of the skill | Checks a change against the synthetic fixture before it ships |

People outside HR (team leads, the employees themselves) do not receive per-person results.

## 2. Problem

HR wants to find, on a reference date, the employees likely to leave voluntarily within the next 180 days
(D-04), early enough to talk with them and fix the cause. The `hr-insight` plugin computes this with bundled
code. This skill moves the computation into written instructions that the model follows, while a script checks
the model's arithmetic (D-19), so that repeated runs give the same numbers (D-05).

The aim is that leavers come from 상 and 중, none from 하 (D-06). 100% recall is the direction, not a pass line;
leavers who stay in 하 are reported as counterexamples every run (D-16).

## 3. Scope

In scope:
- Two skills in a new plugin `plugins/hr-signal/` (D-18): `find-attrition-signals` (D-21), with `scripts/preprocess.py`
  and `scripts/verify.py`, and `make-signal-dashboard` (D-27).
- Grades 상/중/하 (and 미정) for every evaluated person, the labels "보상 점검 대상" and "근태 확인", indicator tables,
  a Korean report, and two offline HTML dashboards.
- Checking grades against exit records when the workbook has them (D-02).

Out of scope:
- Changes to `plugins/hr-plugin` or `plugins/hr-skill-lite`.
- Per-person action plans, versions for team leads.
- Fitting rules or thresholds to the month's exit records (D-02); relation rules between indicators (D-14);
  the workload x low reward table (D-15).

## 4. Functional requirements

| ID | Requirement | Source |
|---|---|---|
| R-01 | A script reads the workbook, removes identifiers and writes pseudonymized tables. The model never opens the workbook or `private/` | D-01 |
| R-02 | The model sees only sheet names, column names and value kinds of non-identifying columns, and writes a column mapping; the script validates it against the schema before applying it | D-08 |
| R-03 | A scoring column that cannot be mapped is recorded; that month gets no grades, only indicator tables and observations, and section 1 of the report says why | D-09 |
| R-04 | Indicators and thresholds live in one settings document under `references/`: rating drop (previous minus latest >= 1 grade), promotion held, 25+ months since promotion, pay under 0.95 of the band midpoint, overtime increase (last 3 months minus the 6 before >= 2.0 hours and >= 30%). Early tenure is shown, not scored | D-03, D-13 |
| R-05 | Four dimensions: rating, growth, pay, workload. 상 when 3/4 or more of the judged dimensions fired (capped at 10% of people), 중 when 1 or more, 하 when none | D-07, D-12 |
| R-06 | A dimension that cannot exist yet (hired too late) is "not applicable" and the person is judged on the rest; a dimension with more blanks than allowed is "lost" and the person is 미정, shown apart and left out of the verdicts | D-10 |
| R-07 | The model computes indicators and grades from the settings document; `verify.py` recomputes them with the same rules and names every difference; the model fixes its tables until no difference is left | D-19 |
| R-08 | Thresholds are absolute. The report shows, per indicator, the share caught and where the threshold sits in the distribution, and warns when the share moves a lot from the last run | D-13 |
| R-09 | With exit records: lift of 상, recall of 상+중, share flagged, and the leavers graded 하 as counterexamples. Results are told from the leavers' side first ("46 leavers, 33 in 상/중"). Leavers for other reasons are left out of the check | D-06, D-16, HANDOFF 8 |
| R-10 | When 상+중 exceeds 50% of evaluated people, section 6 of the report says so and the grades stay | D-17 |
| R-11 | Table columns, file names and the report template are fixed | D-05 |
| R-12 | Names, employee numbers, age, sex and survey answers are not used and not printed. Leave status is read only for R-13, never scored | AGENTS.md, HANDOFF 8, D-20 |
| R-13 | People on leave on the reference date and people whose contract ends within 90 days after it get no grade ("대상 아님") and are left out of the check; the report gives only their count | D-20 |
| R-14 | People who meet the talent rule get at least 중 and the label "보상 점검 대상" in `calc.csv`, the report and the dashboard. The label is shown with the grade, never instead of it | D-23 |
| R-15 | People absent on 1 day or more in the reference month and the 5 before carry the label "근태 확인"; the grade does not change | D-24 |
| R-16 | `make-signal-dashboard` writes an HR version (person rows by pseudonym, grade, labels, filters that only show or hide) and a shared version (team counts of grades and labels only). Both work offline | D-27 |

## 5. Completion criteria

The skill is done when all of these hold on the synthetic fixture
(`plugins/hr-plugin/evals/fixtures/synthetic/hr_fixture_2026-04-30.xlsx`):

| ID | Criterion | How it is checked |
|---|---|---|
| C-01 | Two runs on the same input give the same computed table, byte for byte, and equal to the answer key | Answer key script, file comparison |
| C-02 | `verify.py` reports no difference at the end of every run | Its exit code and output |
| C-03 | Lift of 상 >= 2.0 | Report numbers, recounted by script |
| C-04 | Recall of 상+중 >= 70%, with the people flagged by the risk rules at most 50% of evaluated people (D-25) | Same |
| C-05 | Edge cases pass twice each: no exit records, few leavers, cap reached | Trial records |
| C-06 | Preprocessing variants pass: a renamed column, a missing scoring column, a missing optional column | Trial records |
| C-07 | No name or employee number in any output file or reply | Script scan of outputs and traces |
| C-08 | Each `SKILL.md` under 500 lines; each step states how much judgment it allows | Line count, reading |
| C-09 | The shared dashboard has no person rows, pseudonyms or per-person labels; both dashboards show the same counts as `calc.csv` | Script check of the HTML |

With D-20 to D-31 the rebuilt answer key (`rebuild-1/final.py`) gives 상 10 / 중 88 / 하 79 over 177 graded, lift 2.08,
recall 33/44 = 75.0%, and 84/165 = 50.9% flagged by the risk rules plus 6 lifted by D-23: C-03 passes by 0.08 and
C-04 misses the cap by 2 people, as the draft did.
C-03 and C-04 are measured on the data the boundaries were chosen on, so passing them shows the skill reproduces
the draft, not that it predicts on other data.

## 6. Open items

| Item | Why it is open |
|---|---|
| Behavior indicators | D-11 keeps them undefined until they can be set without labels |
| Negative tenure | The draft table script does not drop people hired after the reference date |
| Development records | The draft, scripts and trial records named in `HANDOFF.md` section 9 stayed on another computer. The answer key was rebuilt from the decisions and reproduces every draft figure (`tools/workspace/workspace.sh hr-signal find-attrition-signals`, `rebuild-1/`); the draft text and its trials are not recovered |
