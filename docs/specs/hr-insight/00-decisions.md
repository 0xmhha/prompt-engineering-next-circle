# HR Insight — Decision Log

Decisions for the HR Insight plugin, made one at a time in conversation.
Later spec documents cite these IDs instead of restating them.

| ID | Topic | Status |
|---|---|---|
| D1 | Audience and unit of output (individual vs. organization) | Decided |
| D2 | Prediction target (horizon, exit types) | Decided |
| D3 | Privacy and ethics boundary (columns used, what is forbidden) | Decided |
| D4 | Analysis method (rule scoring, statistical model, hybrid) | Decided |
| D5 | Input data contract (fixed workbook schema vs. generic mapping) | Revised by D19 |
| D6 | Execution structure and packaging (where code lives, shared tools) | Decided |
| D7 | Dashboard form and filters | Decided |
| D8 | Verification and definition of done | Decided |
| D9 | HR domain research (scope and record) | Closed |
| D10 | Division of work between LLM and code tools | Decided |
| D11 | Source of v1 scorecard values | Revised by D13 |
| D12 | Pass line for the v1 holdout test | Revised by D23 |
| D13 | Research loop on the fixture's outcome labels | Decided |
| D14 | Usage limits (what scores must not be used for) | Decided |
| D15 | Runtime: minimum Python version | Decided |
| D16 | Token and time limits per run | Decided |
| D17 | How the holdout workbook is generated | Decided |
| D18 | Individual survey answers in the research | Decided |
| D19 | Column mapping when column names may not leave the machine | Decided |
| D20 | Research first or real-company use first | Decided |
| D21 | What the fallback organization view shows | Decided |
| D22 | Use from other agent projects through an API | Decided |
| D23 | Horizon used for the pass line | Decided |
| D24 | Employees on leave | Decided |
| D25 | Who may open the organization file | Decided |
| D26 | Audit log retention | Decided |
| D28 | Where research and holdout code live | Decided |
| D29 | Rule for choosing the horizon | Decided |
| D30 | Equal scores at a band boundary | Decided |
| D31 | Employees who object to the processing | Decided |
| D32 | Replacement-cost estimate in the organization file | Decided |

Order: D9 ran first, because its findings ground D2–D5.

**Baseline rule (user, 2026-12-07):** build against the recommended baseline,
then tune through testing. Tuning happens in versioned config changes
(v1 → v1.1); the privacy invariants in D3 are never loosened.

**Provenance rule (user, 2026-12-07):** verification, analysis and decisions
rest only on the research in `research/`, the synthetic workbook, and this log.
Prototype code written elsewhere in the repository is not a source.

---

## D1. Audience and unit of output

**Decided: two layers.** The organization view is the default. An individual
view is for HR users only, and shows each person's risk drivers together with
suggested supportive actions.

**Priority (user):** "Finding individuals and helping them early is the purpose
of this plugin." So the HR-only file carries, for each person, one to three
drivers with their actual values and dates, suggested supportive actions, and the
team context. Leak risk is handled by D3 and D7 (separate files, no individuals
in the organization file), not by thinning the HR file.

**Realization (user direction):** a local generator tool composes feature blocks
into a single self-contained HTML file. Better alternatives may be proposed.

**Options not chosen**

- Organization only — fails the stated goal of finding at-risk employees; teams of
  7–9 people make aggregates nearly individual anyway.
- Individual list first — fastest to build, but a bare score list invites misuse.

**Known limitation:** a local HTML file cannot enforce access control. Separation
of the two layers must come from how files are generated and handled.

---

## D2. Prediction target

**Decided (reopened and closed 2026-12-08): output carries both a ranking and a
probability.** The user's reason: "to find an accurate reference point, the
validation stage attaches exit labels, and both the ranking and the probability
must be included."

- **Ranking:** a points score and bands (top 10% / next 20% / rest), available
  for any workbook.
- **Probability on labeled data (validation):** calibrated against voluntary
  exit within the chosen horizon.
- **Probability on real, unlabeled data:** the slope linking score to
  probability comes from the fixture. The user enters the company's annual
  voluntary turnover rate, and the intercept is solved so that the mean
  probability equals that rate converted to the horizon,
  1 - (1 - r_annual)^(horizon_days / 365), assuming a constant monthly exit rate
  (exact solve; a plain odds shift overstates total
  exits by about 17–21%). Probabilities are shown as rounded intervals next to
  the band, labelled as modelled from the entered rate, never as a bare decimal.
- **Horizon:** 90 and 180 days are compared inside the D13 research and one is
  frozen before the holdout test. The user stated the 180-day window is not
  certain.
- Contract end and involuntary exit are shown separately and never counted as
  risk.

**Why:** real workbooks lack leaver records (user: leavers' records are usually
removed at exit), and turnover rates differ by company. Reusing the fixture's
formula as is would overstate a high-band person's probability about fourfold at
a 10% annual rate. With 46 events the slope's standard error is about 0.20, so
intervals for the top band span roughly ±5 to ±12 points, before any error from
moving to a real company.

**Options not chosen:** ranking only on real data; the fixture's formula applied
unchanged.

---

## D3. Privacy and ethics boundary

**Decided:**

- Survey answers feed only aggregates (k ≥ 5) unless the user confirms the
  survey was explicitly identified with the analytics purpose disclosed.
- No identifier reaches the LLM, pseudonymized or not. The LLM reads schema and
  suppressed aggregates only.
- Every displayed aggregate needs at least 5 people (10 for free-text themes),
  with complementary suppression.
- Protected attributes stay out of the score and are used only in a separate
  fairness audit.

- Per-person explanations in the HR-only file are assembled by code from a
  phrase table, one entry per driver and suggested action. The LLM writes that
  table in advance from driver definitions, without any personal data.

**Re-asked 2026-12-08 with three options; the user chose A (strict).** Options
not chosen: send de-named per-person driver values to the LLM so it writes each
explanation (in teams of 7–21 people, tenure band, team and grade can still
identify a person); additionally use individual survey answers and lower the
threshold to 3.

Grounding: `research/README.md` findings 6, 9, 11, 12; `research/c-legal-ethics.md`
sections 2.4–2.6 and 3.

---

## D4. Analysis method

**Decided (reopened after D13, 2026-12-08): compare a fixed short list of models
by nested cross-validation inside the fixture, then freeze one before the
holdout.** The user's reason: "the purpose is to find the model through
research."

The list, all within about 2.2 parameters at 46 events:

- **M0 (added 2026-12-08, user chose B):** a label-free score. Which direction
  of each signal means higher risk is fixed in advance from the research; the
  weights come from the first principal component of the signals in each
  company's own data, without exit labels. Idea taken from an external analysis
  report the user supplied; its reported accuracy was not reused because it
  was tuned on the same fixture labels.
- **M1:** the research scorecard (D11 starting values) with one calibration
  slope.
- **M2:** signals grouped into two sub-scores (pay and career; behaviour and
  context), two non-negative weights fitted by cross-validation.
- **M3:** logistic regression over the 6–8 allowed features, with ridge
  shrinkage toward the research weights; the penalty is chosen in the inner
  loop.

Rules:

- At most 12 attempts in total, each logged with its settings and results.
- Nested cross-validation (for example outer 5 folds × 20 repeats, inner 5
  folds); selection happens only inside the inner loop.
- Reported per attempt: out-of-fold AUC with interval, Brier score, calibration
  slope, and how often each weight changes sign across folds.
- If the difference is not clear, the simpler model wins, in the order M1, M0,
  M2, M3 (user, 2026-12-08). M1 and M0 both fit only one calibration slope to
  labels, but M0 also estimates its weights from each company's data, which can
  drift toward an unrelated factor; M0's weights are kept non-negative. The winner and its D2 calibration slope are frozen before the holdout.

**Why:** the user wants the research to find the model (D13). At 46 events,
data-driven weights are unstable and can flip sign (`research/a-turnover-prediction.md`,
lines 118 and 250), so the menu is short and fixed in advance, and the choice is
made inside the validation loop so the reported number stays honest.

**Options not chosen:** M1 only (safest, but blocks the research); M2 only;
M3 only (most detail, least stable).

The original decision (research scorecard fixed before outcomes, ridge only as a
sensitivity check) is replaced.

---

## D5. Input data contract

**Revised by D19:** for workbooks other than the fixture, code maps columns
first with an alias dictionary; the LLM proposal is optional. The record below
is the original decision.

**Decided: canonical schema with a mapping file, plus an LLM mapping proposal
from header names only.** The fixture workbook ships with a ready mapping. For
other workbooks, the skill shows the LLM the sheet and column names (never cell
values). The LLM proposes a mapping to the allow-list classes, the user
confirms it, and a deterministic tool applies it. Unknown columns are dropped;
unique identifiers are hard-dropped at load.

**Consequence:** header names are untrusted input. They are sanitized and
treated as data, never as instructions (`research/README.md`, input sanitizer).

**Options not chosen:** fixed fixture schema only; mapping file written by hand
with no LLM proposal (better for organizations that forbid sending even header
names to an external API).

---

## D6. Execution structure and packaging

**Decided:**

- The personal-data masking tool lives in `tools/pii-masker/` as a shared tool,
  and a documented packaging step copies it into the plugin (AGENTS.md rule 7).
- The HR scoring engine lives inside `plugins/hr-insight/`, because it has one
  consumer.
- Code uses Python 3 and the standard library only, with no third-party
  packages.

**Options not chosen:** all code inside the plugin; both the masking tool and
the scoring engine in `tools/`.

**Note:** the repository has no CI yet, so a check that the copied files match
their source needs either a new workflow or a local script.

---

## D7. Dashboard form and filters

**Decided:** two separately generated self-contained HTML files, an organization
file (default) and an HR-only file. In the organization file:

- one-dimension filters (org unit, job family, grade, tenure band), each
  precomputed with k = 5 and complementary suppression;
- two-condition filters only at division level (for example division × tenure
  band), with suppression checked across rows and columns by the post-build
  auditor;
- no two-condition filters inside teams. Team-level questions such as
  "marketing team, tenure under 1 year" are answered in the HR-only file.

**Why:** in the fixture, 45 of 65 team × tenure-band cells hold 1–4 people, and
the marketing team has one person under 1 year; division × tenure band has 13 of
20 cells at 5 or more. Cross-tabs inside small units are allowed only when every
cell meets k (`research/c-legal-ethics.md`, section 2.4).

**Options not chosen:** fixed views without filters; one-dimension filters
only; free multi-dimension filters down to team level.

---

## D8. Verification and definition of done

**Decided: two layers.** Layer 1 checks the deterministic engine: as-of leakage,
metrics with confidence intervals, naive baselines, band ordering, fairness
audit, invariant tests. Layer 2 checks the LLM skill and outputs: numbers in the
narrative match the safe summary, supportive-only actions, adversarial input
fixtures, post-build HTML audit.

A second synthetic workbook, generated without looking at the current one's
outcomes, is required as the holdout test.

**Model-swap consistency test (re-asked 2026-12-08 with three options; the user
chose C):** the same fixture is run with different Claude models. Numbers,
bands and probabilities produced by code must be identical; the LLM's narrative
must pass the number-match and forbidden-phrase rules on every model. The user's
reason: "results must stay consistent even when the model changes." This is
safe to run on several models because the LLM reads only schema and suppressed
aggregates (D3).

Options not chosen: two automated layers without the model-swap test; automated
code layer with a human checklist for the LLM layer.

Thresholds proposed in the working draft (for example the leakage alert level
and permutation counts) are proposals, not decisions, until reviewed.

---

## D9. HR domain research

**Closed (user, 2026-12-08):** the research ends with the three reports, the
synthesis and the verification notes. Further evidence comes from the D13
research loop, recorded in its attempt log, not from new literature review.

**Purpose (user):** the research exists to make D1–D5 decidable, and to find the
capabilities the skills need.

Findings: [`research/README.md`](research/README.md) (synthesis), three reports
in `research/`, and [`research/verification.md`](research/verification.md),
which overrides the reports where they differ.

---

## D10. Division of work between LLM and code tools

**Decided (user principle):** decisions that need judgment are made by the LLM
through explicit skill prompts. Anything that can be done deterministically is a
code-level tool, and the skill calls the tool to process data. The goal is token
efficiency.

Implications for later topics:

- Data loading, cleaning, as-of cut-off, feature computation, scoring, small-group
  suppression and HTML generation are tool candidates.
- Interpreting drivers, choosing actions, and writing narrative summaries are LLM
  candidates.
- Personal data should reach the LLM only after masking or aggregation (see D3).

**Re-asked 2026-12-08 with three options; the user chose A (code first, LLM for
judgment only).** The LLM proposes header mappings from names (D5), writes the
per-driver phrase table without personal data (D3), and writes the organization
summary from suppressed aggregates. Numbers, bands, probabilities, and which
drivers and actions each person sees are chosen by code, so the D8 model-swap
test can check them.

Options not chosen: let the LLM also pick which teams to highlight and how to
order actions (varies by model, against D8); templates for everything including
the organization summary (removes the judgment the principle assigns to the
LLM).

---

## D11. Source of v1 scorecard values

**Revised by D13:** research values are the starting point, not fixed values.
They may be adjusted by cross-validated research inside the fixture, and are
frozen before the holdout test. The record below is the original decision.

**Decided: values come from the research, fixed before the holdout test.** Where
the research gives no number, the value is marked as a judgment. Values chosen
by looking at the fixture's outcome labels are not used.

**Why:** an earlier exploratory scorecard set its cut-offs after looking at the
fixture labels, and three of them contradict the research: lateness
(`research/a-turnover-prediction.md` rates it weak, "low weight or omit"), band
sizes (top 10% / next 20% / rest), and the compa-ratio cut-off (about 0.95).

**Options not chosen:** use the exploratory values; use research values and
keep the exploratory values as a comparison arm.

Working value table: `scorecard-v1-research-draft.md` (draft, reviewed twice).

---

## D12. Pass line for the v1 holdout test

**Revised by D23:** the pass line uses the horizon frozen in the research (D2),
not a fixed 180 days. The record below is the original decision.

**Decided:** v1 is done when, on the unseen synthetic holdout:

- the safety checks report zero violations (as-of leakage, personal data in the
  organization file, small-cell suppression, security fixtures); and
- for 180-day voluntary exit, the lower bound of the 95% confidence interval of
  the AUC is above 0.5 (DeLong, tie-aware, since scores are integers).

Naive single-variable baselines are reported as diagnostic alerts, not as a pass
condition. If v1 fails, the failure is reported and v1.1 is built from research
rationale, not by refitting to the holdout.

**Why:** with 186 people and 46 events, a scorer whose true AUC is 0.70 passes
this line about 99% of the time, while a fixed line of AUC ≥ 0.70 would fail it
about half the time and push toward refitting, against D11. Two independent
Hanley-McNeil calculations agreed; no outcome from the current workbook was used.

**Holdout design note:** the holdout generator must let factors the scorecard
cannot see affect exits, so the test is not tautological.

**Options not chosen:** safety checks only (passes a useless scorer); AUC ≥ 0.70
and beating every baseline (needs about 720 people to pass reliably).

---

## D13. Research loop on the fixture's outcome labels

**Decided:** model building may iterate on the fixture's outcome labels, using
cross-validation inside the fixture (for example five folds), with every attempt
logged. Features are cut at as-of 2026-04-30; labels run to 2026-10-27. The
final accuracy is measured once, on the unseen second synthetic workbook (D12).

**Why:** the user's stated purpose is research that finds which factors and
which mathematical model give a meaningful turnover-risk result. Testing on the
same labels used for tuning overstates accuracy, and 46 events support only
about two parameters (`research/verification.md`, rows 18 and 40). Keeping the
final test on unseen data keeps the reported number honest.

**Options not chosen:** iterate on the fixture alone and report that score;
no iteration (research values fixed, the original D11).

---

## D14. Usage limits

**Decided:** scores, bands and probabilities are for supportive conversations
and help only. They must not be used for discipline, performance ratings, pay
decisions, dismissal, or exclusion from promotion. The user's reason: "there
must be a record that it was used only for support."

- The limit is stated in the README, in the header of both HTML files, and in an
  employee notice template shipped with the plugin.
- Building the HR-only file asks for the purpose, and the audit log records the
  purpose, who ran it and when.
- The final decision on any action is made by a person; the plugin documents this
  review step and never triggers an HR action itself.

**Why:** decision support with meaningful human review is not an automated
decision, and the plugin must require a documented human review step and ship a
notice template (`research/c-legal-ethics.md`, lines 20–21). The audit log is
already in the capability list (`research/README.md`, section 3), so recording
the purpose adds one field.

**Limit:** a person can still state a false purpose; the log makes misuse
traceable, not impossible.

**Options not chosen:** state the limit in documents only; no limit.

---

## D15. Runtime

**Decided:** Python 3.11 or later, standard library only (D6). Every tool checks
the interpreter version first; if it is older, it stops and prints how to
install a supported Python. Nothing is downloaded automatically.

**Why:** macOS ships Python 3.9 as `/usr/bin/python3`, which reached end of
life in October 2025 (PEP 596, not re-checked in this session). The author's
Python guidelines target 3.11+. Downloading an interpreter at run time would add
a supply-chain and network dependency to a tool that handles personal data.

**Options not chosen:** Python 3.9+ so the macOS default works without
installation; Python 3.11+ fetched automatically by uv.

---

## D16. Token and time limits per run

**Decided:** measure first, then freeze. While building v1, LLM input tokens,
output tokens and wall-clock time are measured on the fixture. The limit is set
at 1.5 times the measured value (a judgment multiplier) and frozen before v1 is
done. A run over the limit prints a warning and is recorded in the audit log.
The cost of the D8 model-swap test is recorded the same way.

**Why:** the goal is token efficiency (D10), and the LLM reads only schema and
suppressed aggregates (D3), so real usage is unknown until measured. This
follows the baseline rule: build, then tune through testing.

**Options not chosen:** measure and report with no limit; fixed limits chosen
now (20,000 input tokens, 5 minutes) without a basis.

---

## D17. How the holdout workbook is generated

**Decided:** a blinded generator plus control workbooks. The user's reason: "it
must be confirmed that the test actually works."

- **Who:** a separate agent that has not seen the v1 scorecard, its drafts or
  the D13 attempt log. It reads only the input schema (D5) and the research.
- **Realistic workbook (the D12 test):** smooth risk curves rather than v1's
  step cut-offs, a different tenure pattern, real promotion contrast, small
  teams, distractor columns, competing exit types, and rows dated after the
  as-of date (to exercise the leakage gate). Unobservable factors are added so
  that the best possible model on observable data reaches an AUC of about
  0.72–0.78 (a judgment range anchored on `research/README.md` finding 1). The
  generator checks this itself, prints only pass/fail and the file hash, and
  seals the details until the single D12 run is done.
- **Controls:** a workbook with random exits (true AUC 0.5; v1 must fail it) and
  one with a single research effect reversed (v1 must report the failure
  honestly).
- All three are generated and hashed before the D13 research starts.

**Residual risk:** the generator and v1's starting values both draw on
`research/a-turnover-prediction.md`, so mirroring is reduced, not removed.

**Options not chosen:** the v1 author perturbs the fixture's generator; the
blinded realistic workbook alone, without controls.

---

## D18. Individual survey answers in the research

**Decided:** the default model uses no individual survey answers. M0–M3 are
compared without them and the winner is frozen as the default. One extra
attempt, inside the 12-attempt cap, adds the fixture's individual survey
answers to the winner; that variant is frozen as an optional model, switched on
only for a company that passes the D3 check (survey explicitly identified, with
the analytics purpose disclosed). Both models get their own D2 calibration and
D12 holdout result.

**Why:** most real surveys are collected under an anonymity promise, so a model
that needs survey answers would be unusable in most companies. An external
analysis report claims survey answers were the strongest signal in the fixture
(computed with labels, not verified); one attempt measures how much they add.

**Options not chosen:** aggregate-only in the fixture too (no measurement of the
survey's value); survey answers in every candidate (the frozen model would need
them).

---

## D19. Column mapping when column names may not leave the machine

**Decided:** code maps columns first, using the standard column names and a
dictionary of common aliases. Only the columns it cannot map are written to a
mapping file for the HR user to fill in. Sending column names to the LLM is an
option, used only where the organization allows it.

**Why:** some organizations forbid sending even column names outside. A
dictionary in code needs no external call and gives the same result whichever
model runs, which matches D8.

**Options not chosen:** not supporting such organizations (they could not use
the plugin); a fully manual mapping file (accurate but slow when there are many
columns).

---

## D20. Research first or real-company use first

**Decided:** in stages. The research loop (D13) fixes the model first, and the
real-company tool is built on that frozen model. If the model does not pass the
D12 line, the tool does not show individual scores; it shows only the
organization-level view.

**Why:** the user named two purposes, getting meaningful results from the
sample and finding individuals early to help them. Naming individuals with a
model that failed the pass line would flag the wrong people, while the
organization-level view names no one and is useful whatever the research finds.

**Options not chosen:** research only, with no tool until the model passes
(nothing usable if the research runs long); tool first, model later
(individuals named by an unvalidated score).

---

## D21. What the fallback organization view shows

**Decided:** when the model fails the D12 line and only the organization-level
view ships (D20), that view shows only values computed without the model, such
as overtime, leave, the distribution of pay position, and team survey means.
Groups below the D3 minimum size are hidden. No model-derived numbers appear,
such as risk counts or expected exits per team.

**Why:** a model that failed the pass line is not validated, and summing its
scores by team does not validate them. Expected exits for a small team can
also point to individuals. The gap was raised by the peer agent.

**Options not chosen:** model numbers with an "unvalidated" label (still read
as reliable); model numbers only when the HR user switches them on (adds a
switch and its logging).

---

## D22. Use from other agent projects through an API

**Decided:** not supported. v1 targets the Claude Code plugin only; no API
integration is built, tested or designed for.

**Why:** the user said API support is not needed. The earlier requirement came
from a role-setup text pasted at the start of the work, not from the user's own
answers.

**Options not chosen:** folder structure prepared for API use; plugin and API
examples both finished in v1; the calculation split out as a standalone command
that other agents call.

---

## D23. Horizon used for the pass line

**Decided:** the holdout pass line (D12) is judged on voluntary exit within the
horizon frozen in the research (D2), the same horizon the product shows. The
holdout workbook's headcount is set so that this horizon yields enough
voluntary exits to keep the power D12 was sized for; the number is set in the
design.

**Why:** if the product showed 90-day probabilities while the test used 180
days, passing would say nothing about the product's accuracy. D12's power
figure was computed for 180 days with 46 exits; 90 days has 22 in the fixture,
so the holdout size makes up the difference.

**Options not chosen:** fixed 180 days (keeps D12's power but does not test the
shipped horizon); measure both and judge on 180 days (pass and product accuracy
diverge).

---

## D24. Employees on leave

**Decided:** employees on leave on the as-of date get no score, band or
probability, and are left out of aggregate denominators. The outputs show only
how many are on leave without a score.

**Why:** while on leave their attendance and overtime records are empty, which
would read as a signal. The reason for leave can be health or family, and
health-related leave is a protected attribute (D3), so using leave status in
the score would bring it in indirectly. The fixture has 3 employees on leave.

**Options not chosen:** score them with a flag and the leave-period signals left
empty; score them like everyone else.

---

## D25. Who may open the organization file

**Decided:** in v1, the HR department only. The organization file's header
states that it is for internal HR use. Sharing with managers is deferred until
the legal review items are settled.

**Why:** a local HTML file cannot enforce access (D1), and a file once sent
cannot be recalled. Teams of 7–21 people make team figures close to individual
(`research/README.md` finding 5), and the legal basis items are still open
(`research/c-legal-ethics.md` section 5). Products in the market show group
risk to managers (finding 6), so a later version may widen access to each
manager's own unit.

**Options not chosen:** a per-unit file for each manager; the current file
shared with all managers and executives.

---

## D26. Audit log retention

**Decided:** the audit log is kept at least 2 years. The plugin never deletes
entries; deletion after 2 years is the company's decision. The README marks the
retention period as an item for legal review.

**Why:** a reviewer stated that access records must be kept 1 year, or 2 years
when sensitive or unique-identifier data is processed (`research/verification.md`
row 31, not yet verified). The fairness audit uses health-related leave, which
can be sensitive data, so most runs would fall under the 2-year rule; a 2-year
floor avoids deciding the condition in code.

**Options not chosen:** 1 year with an automatic 2-year extension on condition;
no period, left entirely to the company.

---

## D28. Where research and holdout code live

**Decided:** a new top-level folder, `experiments/hr-insight/`, holds the
research harness, the pre-registration, the attempt log and, after the single
holdout run, the holdout generator code.

**Why:** an installed plugin is copied whole into Claude Code's cache (AGENTS.md
rule 7), so research code inside the plugin would be installed for every user;
`docs/` holds documents, not code; `tools/` is for tools shared by more than
one project.

**Options not chosen:** `plugins/hr-insight/research/`;
`docs/specs/hr-insight/harness/`.

D27 (what to do with earlier agent drafts) was a housekeeping decision and is
recorded only in the decision session.

---

## D29. Rule for choosing the horizon

**Decided:** 180 days first. If the 180-day winner passes the eligibility gate
written in the pre-registration, the horizon is 180 days; if it does not and the
90-day winner does, 90 days; if neither does, the research has failed and v1
ships the fallback organization view (D20). Raw AUCs of the two horizons are
never compared, because they measure different outcomes.

**Why:** the fixture has 46 voluntary exits within 180 days and 22 within 90,
giving parameter budgets of 2.21 and 1.67 (`research/verification.md` row 18),
so the 180-day estimate is steadier. A rule fixed before the research keeps the
choice from depending on its results.

**Options not chosen:** 90 days first; let the user choose after seeing the
results.

---

## D30. Equal scores at a band boundary

**Decided:** a group of equal scores that straddles a band boundary goes to the
lower band, so High never exceeds 10% (and High plus Medium never exceeds 30%).
The page states how many people were placed lower because of the tie. If the
highest score alone covers more than 10% of scored employees, that group is High
and a banner says so.

**Why:** scores are small integers, so ties are common. The research advises a
short, ranked list: "in a 186-person firm, a list of 30 'high risk' names will
mostly be people who stay" (`research/b-hr-practice.md` line 207). Splitting a
tie by an arbitrary order would give equal scores different bands, which the
per-score driver explanation (`research/c-legal-ethics.md` line 331) could not
account for.

**Options not chosen:** ties go to the higher band; split ties by a fixed order
such as employee ID.

---

## D31. Employees who object to the processing

**Decided:** `build --exclude-ids <file>` reads a local list of employee IDs
whose data must not be processed. They are removed at load, before any feature,
score or aggregate is computed, so they appear neither in the HR-only file nor
in organization counts. The audit log records only how many were excluded.
Whether an objection is valid is the company's judgment; the plugin processes
the list it is given.

**Why:** PIPA Art. 37-2 gives rights to refuse automated decisions and to ask
for explanation and review, and the refusal right reaches further when the
employer relies on legitimate interest (`research/c-legal-ethics.md` section
2.1.1 and line 71). Using an objector's data even in aggregates would continue
the processing. Deleting rows by hand in the workbook leaves no record.

**Options not chosen:** exclude from the HR-only file only, keeping
organization counts; no exclusion in v1.

---

## D32. Replacement-cost estimate in the organization file

**Decided:** the organization file shows replacement cost as a range, not one
number. Three scenarios, 20%, 33% and 100% of annual salary, are shown by
default, each with its source, and HR can change the percentage. The amount is
computed from expected exits and the salaries of the people concerned, and is
labelled as not a forecast. Groups under 5 people are hidden. With a failed
model (fallback view) no cost is shown.

**Why:** published estimates disagree by up to ten times (CAP median 21%, Work
Institute 33%, Gallup 0.5–2 times salary), all from US studies; the only Korean
figure is an anecdote on hiring cost alone. The research advises letting HR
enter its own multiplier and showing low, middle and high scenarios with their
sources, and not presenting the number as a forecast
(`research/b-hr-practice.md` lines 13 and 61–69).

**Options not chosen:** no cost estimate in v1; a single fixed 33%.

**Recommendation history:** the design draft first proposed leaving cost out.
The recommendation changed to this option after re-reading the research text
while preparing the question.

---

## D33. Removing aggregate suppression for HR-internal dashboards

**Decided:** because v1 is strictly for internal HR department use (D25),
aggregate dashboards (`org-dashboard.html`, `hr-local-dashboard.html`, fallback
view, and `safe_summary.json` aggregate tables) display full group counts,
band counts (`High`/`Medium`/`Low`), expected exit rates, 2D division slices,
team funnel points, replacement-cost division rows, driver themes, and fairness
audit rows without `k = 5` or complementary suppression by default
(`suppress_aggregates = False`). In fairness and statistical tables, subgroups
with `n < 5` are shown with an explicit small-sample caution tag (`소표본 n<5 ·
해석 주의`) rather than hiding the entire attribute. The strict `k = 5` and
complementary suppression engine remains available behind an opt-in
`--strict-suppress` flag if external or manager-level sharing is enabled later.

**Why:** HR already holds authorized access to the underlying workforce roster,
so preventing subtraction/differencing attacks against HR hid most team,
division, grade, and tenure breakdowns (`억제됨`) and made the dashboard
unusable for routine HR review. Individual row-level records, employee IDs, and
names remain strictly excluded from `org-dashboard.html` and
`safe_summary.json` (LLM boundary).

**Options not chosen:** keeping mandatory `k = 5` complementary suppression on
HR-internal views; lowering `k` to 3 (still triggers cascading suppression on
small teams and High-band splits).

---

## D34. Employee name masking in HR-local outputs

**Decided:** every employee name written to the HR-only local dashboard
(`hr-local-dashboard.html`) and its canonical JSON payload is masked by
replacing middle character(s) with `*` (`홍길동` → `홍*동`, `남궁민수` →
`남**수`, `이산` → `이*`, single-character name → `*`; multi-word names apply
the same rule per whitespace-delimited token). Raw unmasked names never appear
in visible text, search attributes, embedded JSON, or CSV exports; HR
identifies exact records via `employee_id` alongside the masked name. An
independent post-build check verifies zero unmasked names (length ≥ 2) leak into
`hr-local-dashboard.html`.

**Why:** reduces shoulder-surfing and screenshot exposure of full names on HR
workstations while preserving practical operational lookup.

**Options not chosen:** showing full raw names; replacing names completely with
employee IDs alone (harder to scan during HR review meetings).
