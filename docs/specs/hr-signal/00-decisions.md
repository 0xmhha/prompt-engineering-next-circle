# hr-signal: Decisions

| Item | Value |
|---|---|
| Status | Decisions made in conversation on 2026-12-11. Implementation has not started |
| Goal | An attrition-risk skill whose indicators and grades the model computes from written instructions, not from bundled scoring code, and that gives the same numbers on repeated runs |
| Origin | The `hr-insight` plugin measured risk with deterministic code. This plugin keeps the indicators that held up there and in new experiments, and moves the computation into the skill's instructions |
| Data | Synthetic only: `plugins/hr-plugin/evals/fixtures/synthetic/hr_fixture_2026-04-30.xlsx` (186 people, reference date 2026-04-30). Every threshold below was chosen on this one company and must be checked again on other data |
| Experiment records | Kept outside the repository in the development workspace (`tools/workspace/workspace.sh hr-plugin llm-signal-guidance`); the numbers that decided each choice are quoted below |

## Decisions

| ID | Decision | Choice | Rationale |
|---|---|---|---|
| D-01 | Data access | The model reads pseudonymized tables only. A script removes identifiers and reshapes the workbook; it never compares a value with a threshold | Names and employee numbers never enter the conversation |
| D-02 | Use of exit records | Exit records only check the grades. They never change rules or thresholds during a run | Fitting one month of exits teaches the score the past |
| D-03 | Dimensions | Four scored dimensions: rating (rating drop), growth (promotion held, or 25+ months since promotion), pay (pay under 0.95 of the band midpoint), workload (overtime increase). Early tenure is shown, not scored | Relative risk on the fixture: rating 2.33, growth 1.90, pay 1.96, workload 2.24 |
| D-04 | Horizon | Voluntary exit within 180 days after the reference date | Matches the `hr-insight` horizon; 46 voluntary leavers in the fixture |
| D-05 | Consistency | Repeated runs must give the same numbers, files and report structure; table columns and the report template are fixed | User requirement |
| D-06 | Verdicts | Two tiers. 상 is judged by lift (leave rate of 상 over the overall rate). 상+중 is judged by recall (share of leavers graded 상 or 중) | The user's aim: leavers should come from 상 and 중, none from 하 |
| D-07 | Grades and targets | 상 = 3+ dimensions fired (capped at 10% of people), 중 = 1-2, 하 = 0. Targets: lift of 상 >= 2.0; recall of 상+중 >= 70% | Chosen after seeing the fixture (12/85/89 people, lift 2.41, recall 71.7%) |
| D-08 | Preprocessing | A separate stage. A script reads, moves and pseudonymizes values. The model sees only sheet names, column names and value kinds of non-identifying columns, and writes a column mapping; the script validates it against the schema before applying it | Lets column changes in the source be handled and tested in one place |
| D-09 | Unmapped scoring column | Preprocessing records it and continues. Analysis gives no grades that month, writes the indicator tables and observations, and states the reason in section 1 | A grade built on a missing dimension would be silently lower |
| D-10 | Undecidable dimensions | "Not applicable" (hired too late for the value to exist): judge on the remaining dimensions. "Lost" (more blanks than allowed): grade 미정, shown apart and left out of the verdicts. Preprocessing separates the two by hire date | 미정 leavers were new hires without history, not data loss (base: 6/30 = 20.0% against 26.4% overall) |
| D-11 | Score structure | Cause dimensions (growth, pay, workload) and behavior dimensions (rating drop and behavior indicators still to be defined). Until behavior indicators are defined without labels and watched outside the score, grade by the number of dimensions fired | Fixture: cause and behavior together 10/16 = 62.5%, neither 13/85 = 15.3% |
| D-12 | Boundary for people with fewer judged dimensions | Ratio boundary: 상 if 3/4 or more of the judged dimensions fired, 중 if 1 or more, 하 if none. Same as D-07 when all four are judged | Without it, people with two judged dimensions can never be 상 |
| D-13 | Thresholds | Absolute thresholds, fixed. The report shows, per indicator, the share of people caught and where the threshold sits in the distribution, and warns when the share moves a lot from the last run ("a lot" is provisional) | Percentile thresholds hide company-wide change and no single percentile fits all indicators (overtime 25%: RR 1.29; pay 10%: RR 1.29) |
| D-14 | Relation rules between indicators | Searched during development, on one half of the evaluated people, and checked on the other half. None is added | 32 relation rules: every candidate that passed re-selected people already caught by rating drop or promotion held; the rest left at 20.0-26.1% against 26.4% overall |
| D-15 | Workload x low reward table | Not in the report | Team-relative definition: 70.0% on the discovery half, 18.2% on the validation half; company-wide definition undecided (cells of 10 and 7) |
| D-16 | 100% recall | The direction of the work, not a pass line. Leavers graded 하 are listed as counterexamples every run | Rules fitted to catch all 23 discovery leavers flagged 72-74% of people and still missed 4-6 of 23 on the validation half (527 further variants on unused columns found nothing) |
| D-17 | Flag cap | 상 + 중 at most 50% of evaluated people; verdict 2 is recall >= 70% within the cap. Over the cap, section 6 reports it and grades stay; repeated excess sends the boundaries back to development | On the fixture, 70% recall needs 51.1% flagged (this draft) or 64.9% (`hr-insight` ranking) |
| D-18 | Plugin | A new plugin `plugins/hr-signal/`. `plugins/hr-plugin` stays as the deterministic reference; `plugins/hr-skill-lite` stays instructions-only | `hr-skill-lite` ships no scripts by design; this skill needs a preprocessing script. Both existing plugins already have an `analyze-hr-attrition-risk` skill |
| D-19 | Who computes | Indicator definitions and thresholds live in a settings document under `references/`. The model computes indicators and grades from it; `scripts/verify.py` recomputes with the same rules and names every difference; the model fixes until it reports none | Keeps the computation in instructions (the original request) while catching drift: the first consistency trial failed on a sentence that had never been tested |

## Comparison on the fixture

| | `hr-insight` | this draft |
|---|---|---|
| Voluntary leavers graded 상 / 중 / 하 | 8 / 10 / 26 (of 44 scored) | 7 / 26 / 13 (of 46) |
| Recall of 상+중 | 18/44 = 40.9% | 33/46 = 71.7% |
| Share flagged | 25.1% | 51.1% |
| Recall at the same 89 people | 65.9% | 71.7% |

`hr-insight` was validated on a different synthetic workbook; this draft's boundaries were set on this one, so the comparison favours the draft.

## Open items

- The skill name (D-18 avoids `analyze-hr-attrition-risk`).
- Behavior indicators for D-11.
- Fix in preprocessing: people hired after the reference date get a negative tenure in the current table script.
- The fixture has 34 regular-raise rows dated before the hire date.
