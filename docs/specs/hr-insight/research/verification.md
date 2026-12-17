# Verification of the D9 Research

An independent agent reviewed the synthesis and reports a, b and c adversarially
on 2026-12-07. This file records the result. The reports themselves are left as
written; where this file disagrees with a report, this file wins.

Legend: **Confirmed** (checked against the source), **Corrected** (the report was
wrong; correction below), **Re-checked here** (verified again in this repository
against the workbook), **Reviewer claim** (raised by the reviewer, not yet
re-checked independently).

---

## 1. Corrections that affect decisions

| Item | Status | Correction |
|---|---|---|
| Synthesis: 180-day label "doubles the parameter budget" | Corrected | Under Riley et al. (2019) at n = 186 the budget goes from about 1.67 to 2.21 predictor parameters (+32%), not double. Only the naive 10-events-per-variable rule doubles. |
| Report a: calibration `logit(p) = a + b * score` uses "2 parameters" | Corrected | Riley's P excludes the intercept, so this is P = 1. It fits the budget for both horizons. |
| Report a: calibration slope at 22 events | Reviewer claim | Slope standard error is large (about 0.33). Use Riley 2021 / `pmvalsampsize` when sizing validation. |
| Report a: tenure has a strong negative effect | Re-checked here | In this synthetic workbook, 180-day voluntary exit by tenure is <1y 17%, 1-3y 22%, 3-5y 38%, 5-8y 12%, 8y+ 36%. It is not monotone. Literature weights must not be hard-coded as truth; the score must report when the data disagrees. |
| Report a: r-to-AUC conversion (.67 / .75) | Reviewer claim | Rubenstein's rho is corrected for both measurement error and dichotomization, Griffeth's only for measurement error, so the conversion double-corrects. Single-predictor AUC is closer to .60-.66. |
| Report a: Kaplan-Meier for competing exits | Reviewer claim | Use the Aalen-Johansen cumulative incidence function when contract end and involuntary exit compete. |
| Report a: Berry et al. (2012) supports withdrawal progression | Reviewer claim | Berry et al. reported weak lateness effects and did not support progression. |
| Report a: team features (prior team exits, manager change) | Reviewer claim | On an active-only snapshot these features are empty: no exits or lead changes before the as-of date are recorded. |
| Survey items share one scale | Re-checked here | Q01-Q08 are `likert5`; Q09 (recommend) is `nps0_10` in both surveys. Items must be standardized before combining. |
| Leakage | Reviewer claim, consistent with our earlier check | Using post-as-of attendance or the presence of a 2026-H1 review gives a fake AUC of about 0.9. The pipeline must filter to on-or-before as-of and assert it. |
| Report b: MOEL S10/A20/B50/C15/D5 evaluation guide | Corrected | That 2016 guidebook belonged to the "two guidelines", which were officially repealed on 2017-09-25. It cannot be cited as current guidance. |
| Report b: annual-leave reading | Reviewer claim | Under-one-year monthly leave (up to 11 days) expires at the end of the first year; Art. 61(2) has its own promotion schedule. Monthly overtime totals cannot verify the weekly 12-hour cap. |
| Report c: pseudonymized IDs may reach the LLM (summary line) | Corrected | Pseudonymized data is still personal data under PIPA. No identifiers, pseudonymized or not, are passed to the LLM. Report c's own later sections already say so. |
| Report c: audit-log retention default of 6 months | Reviewer claim | PIPA safety-measure rules require access records to be kept at least 1 year, and 2 years when sensitive or unique-identifier data is processed. Default must be at least 1 year. |
| Report c: logging view-opens in a static HTML file | Corrected | A `file://` HTML page cannot append to a log or save reviewer sign-offs. Logging belongs to the CLI build and re-link steps, or a local viewer would be needed. |
| Report c: HMAC re-link | Reviewer claim | A keyed hash cannot be reversed; re-linking needs a lookup table on disk, which must itself be protected and destroyable. The org-only mode should not create it. |
| Report c: missing rights and rules | Reviewer claim | Add the right to request review (Art. 37-2(2), Decree 44-2/44-3), final PIPC Notice No. 2024-9, EU Reg. 2026/1744 Art. 4a (bias detection), California CCPA ADMT rules, and Colorado's current status. |
| Report c: missing security threats | Reviewer claim | Prompt injection through workbook headers or free text, stored XSS in generated HTML, CSV formula injection on export, hidden sheets and comments. |

## 2. Confirmed

- Rubenstein et al. (2018) and Griffeth et al. (2000) effect sizes as quoted.
- Riley et al. (2019) arithmetic: 1.67 parameters (90-day), 2.21 (180-day).
- AUC 0.75 with 22/164 has a Hanley-McNeil 95% CI of 0.628-0.872. With integer
  score ties, prefer DeLong or a stratified bootstrap.
- PIPA Art. 37-2 scope and Decree 44-3/44-4; Art. 28-2/28-5 reasoning that the
  individual view cannot rest on pseudonymization.
- EU Reg. 2026/1744: Annex III high-risk obligations apply from 2 Dec 2027.
- LLM API use is entrustment (Art. 26) and a cross-border transfer (Art. 28-8).
- CAP 21% median, Work Institute 33%, Gallup 42% / 45%, KEF 27.7% / 32.5%. The KEF
  figures are from 2016 and are stale.

## 3. Reviewer's exploratory scoring (not a decision)

The reviewer built a leak-free scorecard on the workbook for the 180-day voluntary
label: AUC 0.751, top-20 precision 60% (lift 2.43). Without individual survey data
it reached AUC 0.737, top-20 precision 50%. These numbers have not been
reproduced here and were obtained by looking at the outcome, so they are evidence
that a simple scorecard can work on this fixture, not a validated result.
