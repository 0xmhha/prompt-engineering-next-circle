# D9 Research — Synthesis

Desk research run on 2026-12-07 to make decisions D2–D5 decidable and to list the
capabilities the skills need. Three reports:

| Report | Question |
|---|---|
| [a-turnover-prediction.md](a-turnover-prediction.md) | Which predictors are supported, and which methods are sound for 186 people / 22 events |
| [b-hr-practice.md](b-hr-practice.md) | How HR acts on risk, cost of turnover, standard metrics and dashboard views |
| [c-legal-ethics.md](c-legal-ethics.md) | Korean PIPA, EU AI Act / GDPR, fairness, small-group disclosure, survey confidentiality |

Status: written by research agents and adversarially reviewed; see
[verification.md](verification.md), which overrides the reports where they differ. Items marked "unverified" in the reports stay unverified. The legal
report is desk research, not legal advice.

---

## 1. Findings that change the design

1. **The strongest predictors are not in the data.** Intent to leave (rho .56) and
   job search (.40) are unobservable here. Observable predictors are moderate
   (|rho| about .15–.28): tenure, pay and raise relative to performance,
   absence, manager and engagement survey items, held-back promotion, contract
   end. Expected ranking power is near AUC 0.7. In this synthetic workbook tenure
   is not monotone (3-5y and 8y+ leave most), so literature weights are a
   starting point, not truth. (report a, section 3; verification.md)
2. **The sample supports about two predictor parameters.** With 22 events in 186
   people, the Riley et al. (2019) criterion allows about 1.7 (2.2 with the
   180-day voluntary label). A one-slope calibration of a fixed score uses one. Tree
   ensembles and data-driven multi-feature models are not justified. Even the one
   slope is uncertain at 22 events (standard error about 0.33, reviewer claim), so
   calibrated probabilities are diagnostic and shown with intervals; ranking tiers
   carry the operational use. (report a, section 4; verification.md)
3. **Validation intervals are wide.** An AUC of 0.75 has a 95% CI of roughly
   0.63–0.87. Every metric must be reported with an interval and against naive
   baselines. (report a)
4. **A temporal backtest is not possible with this workbook.** `hr_employees`
   holds only the 186 employees active on the as-of date; no one who left before
   it is present. (Checked in the workbook.)
5. **Teams of 7–21 make raw team rates misleading.** One leaver moves a 7-person
   team's rate by about 14 points. Show expected exits with intervals on a funnel
   plot, and counts next to rates. (reports a, b)
6. **Products show risk by group to managers, not by name.** Individual lists, where
   they exist, are restricted. Minimum group sizes of 5 (10 for free text) with
   complementary suppression are the norm. (reports b, c)
7. **Pay is not the default fix.** Exit-reason surveys disagree on pay
   (Gallup 30% vs. Work Institute 8.2%); career development ranks first in Work
   Institute data. Evidence for specific interventions is thin. (report b)
8. **Korean context changes how features read.** Leave use must be read against the
   legal entitlement by tenure; under-one-year monthly leave (up to 11 days)
   expires at the end of the first year. Overtime relates to the 12-hour weekly
   cap, but monthly totals cannot verify a weekly cap, so they are only an
   approximate overload signal. Ratings sit under forced distribution (a change in
   rating says more than the grade). (report b, section 5; verification.md)
9. **The LLM boundary is a legal boundary.** Anything the model reads is sent to the
   API, which is likely entrustment and a cross-border transfer under PIPA. Scoring,
   masking and suppression should run locally; the LLM should see schema and
   suppressed aggregates. Pseudonymized IDs are still personal data and do not
   go to the LLM either. Using the LLM to score individuals would also bring the
   system closer to the AI Act's "AI system" definition. (report c)
10. **Decision support with real human review is likely outside PIPA Art. 37-2**,
    but explanation duties still shape the output: each flag needs plain reasons,
    data date, and model version. (report c)
11. **Survey answers given under an anonymity or confidentiality promise must not
    feed individual scores.** The plugin should ask what the survey promised.
    (report c)
12. **Protected attributes stay out of the score** (sex, age, nationality, marital
    status, residence, health-related leave), and are used only in a separate
    fairness audit. (reports a, c)

---

## 2. How the findings bear on open decisions

| Decision | What the research narrows |
|---|---|
| D2 Prediction target | 90-day voluntary label has 22 events; 180-day voluntary has 46, which raises the parameter budget from about 1.7 to 2.2. Contract end and involuntary exit should be separate outcomes, not "risk". |
| D3 Privacy and ethics | Column handling table in report c, section 3: exclude, audit only, pseudonymize, aggregate only, ok. Survey confidentiality gate. k = 5 suppression. |
| D4 Method | Literature-weighted points score (6–8 features fixed before seeing outcomes), optionally calibrated with one slope plus intercept (diagnostic only at small event counts; see finding 2); ridge model only as a sensitivity check. Rules-only mode when no outcome data exists. |
| D5 Input contract | Real workbooks will rarely include a leaver label or leavers' history, so calibration and validation must be optional. A header-mapping step with an allow-list is needed regardless of schema. |
| D6 Execution | Local deterministic scripts for every step that touches rows; the LLM reads only safe summaries. |
| D7 Dashboard | Two separately generated files (org, HR-only); funnel plot; counts beside rates; suppression markers; standard filters from report b, section 4. |
| D8 Verification | Metrics with CIs, naive baselines, leakage check (no row after as-of), output audit (no PII in the org file, no network calls). |

---

## 3. Capability catalog, split per D10

Deterministic tools (code):

- **Load and classify**: header mapping to an allow-list (Korean and English),
  load report without values, hard-drop of unique identifiers.
- **As-of cut-off and leakage check**: drop or reject rows dated after the as-of
  date.
- **Data quality audit**: e.g. pay records before hire date, leave requested after
  start.
- **Pseudonymize**: keyed hash; key file kept outside the output folder. A keyed
  hash cannot be reversed, so re-linking needs a lookup table on disk, which must
  itself be protected and destroyable. The org-only build does not write one.
- **Feature builder**: the 6–8 fixed features, with Korean legal baselines for leave
  and overtime, and survey scales standardized (Q09 is 0-10, the rest 1-5).
- **Scorer**: versioned points config; optional calibration and validation with
  intervals.
- **Team aggregation**: expected exits, intervals, funnel limits, k-suppression with
  complementary suppression.
- **Fairness audit**: flag-rate ratios by protected group, only where cells meet k.
- **Safe summary emitter**: the only output the LLM reads.
- **HTML builder and auditor**: renders the views, then checks the org file for
  personal data, post-as-of data and external requests.
- **Audit log**: append-only record of CLI runs, exports and re-links (a static
  HTML file cannot log views); retention at least 1 year, and at least 2 years
  when sensitive or unique-identifier data is processed (reviewer claim).
- **Input sanitizer**: treat workbook headers and text as data, never as
  instructions; escape everything rendered into HTML; guard CSV exports against
  formula injection; report hidden sheets.

LLM judgment (skill prompts):

- Ask the user what the survey promised, the jurisdiction, and the as-of date.
- Interpret drivers per team and pattern across teams from the safe summary.
- Choose and phrase suggested actions from the driver-to-action table (report b,
  section 6), with caveats.
- Decide which dashboard blocks and filters fit the question asked.
- Write notices and narrative summaries from templates.

---

## 4. Open points

- Legal review items in report c, section 5, especially: the PIPA basis for the
  individual view, the AI Act role of an open-source maintainer, Korea's AI Basic
  Act "high-impact" scope, and sending data to the model API.
- Effect-size and citation items marked "unverified" in reports a and b.
