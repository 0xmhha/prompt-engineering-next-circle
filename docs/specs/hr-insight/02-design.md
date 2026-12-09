# HR Insight — Design

How v1 meets the requirements in `01-requirements.md`. Precedence: the decision
log (`00-decisions.md`) wins over the requirements, and the requirements win over
this file. Each section cites the requirements it serves.

Status: draft, started 2026-12-08. Passed the first audit, with its fixes
applied. The five design choices that needed the user (D28–D32) are decided.

---

## 1. Overview

v1 is three pieces of code plus one shared tool, built in the order set by D20.

| Piece | Who runs it | Ships in the plugin | Requirements |
|---|---|---|---|
| Research harness | Plugin author, on the fixture | No | FR-14–FR-22 |
| Holdout generator | A separate, blinded agent | No | FR-23–FR-27 |
| Scoring engine and renderer | The plugin's skills, on a company workbook | Yes | FR-1–FR-13, FR-28–FR-51 |
| `pii-masker` | The engine, at load | Yes, as a verified copy | FR-4, NFR-4 |

The engine is one library used by both the research harness and the plugin, so
the features and scores measured in research are the ones the product computes.

Data flow of one plugin run:

```
workbook.xlsx
  -> inspect   (sheets, columns, row counts, hidden sheets, comments; no values)
  -> map       (fixture mapping -> alias dictionary -> mapping file; LLM optional)
  -> load      (drop unknown and hard-drop columns; ID and name kept in memory)
  -> cut       (as-of cut and assertions)
  -> quality   (counts only)
  -> features  (allowed features only)
  -> score     (frozen model; skipped in fallback mode)
  -> aggregate (precomputed slices, suppression)
  -> safe summary (JSON, aggregates only)  --> LLM writes the organization summary
  -> render    (organization file; HR-only file on request)
  -> audit     (HTML auditor, narrative checks, audit log entry)
```

The LLM sees only the inspect report (schema), the safe summary, and the driver
definitions used to write the phrase table (FR-44, FR-45).

---

## 2. Repository layout

```
tools/pii-masker/                      shared masking tool (D6)
  pii_masker/                          column classes, detectors, generalizers
  tests/
  scripts/sync_to_plugin.py            copy into the plugin and write hashes
  README.md

plugins/hr-insight/                    the plugin (self-contained, AGENTS.md rule 7)
  .claude-plugin/plugin.json
  skills/risk-analysis/SKILL.md        analysis run, HR-only file on request
  skills/dashboard/SKILL.md            organization summary and organization file
  engine/
    run.py                             single entry point; checks Python first
    hr_insight/                        engine package (section 4)
    vendor/pii_masker/                 copied from tools/, with VENDOR.sha256
  config/
    model/scorecard-v1-frozen.json     written once by the research (section 7)
    aliases.json                       column alias dictionary (FR-2)
    mapping-fixture.json               ready mapping for the fixture (FR-2)
    phrases.ko.json                    driver and action phrase table (FR-37)
    forbidden-phrases.json             narrative blocklist (FR-43)
    limits.json                        token and time limits (NFR-5)
  templates/employee-notice.ko.md      notice template (FR-47)
  fixtures/synthetic/                  security and invariant test workbooks
  tests/
  README.md

experiments/hr-insight/                research code, not shipped (D28)
  harness/                             research harness (section 9)
  preregistration.json                 frozen attempt menu, hashed before attempt 1
  experiments.jsonl                    append-only attempt log
  holdout/                             generator code, published after the D12 run
```

Real or fixture workbooks are never stored in the repository; they are passed by
path. `.gitignore` already ignores `*.xlsx` outside `fixtures/synthetic/`.

Skill files (`SKILL.md`) are written in English because they instruct the model;
everything the HR user reads (phrase table, notice template, HTML text) is
Korean. These are not translations of one prompt, so AGENTS.md rule 4 on
bilingual prompts does not apply.

`pii-masker` holds the reusable parts (D6): column-class rules, `hard_drop`
detectors, generalizers such as birth date to age band, and the small-cell
suppression routine. HR Insight v1 writes no pseudonym lookup table (section
8.3), so the tool's keyed-hash helper is not used by v1.

The research harness imports the engine from `plugins/hr-insight/engine/` by
path. This is allowed because the harness is not shipped; the plugin itself
never refers outside its directory.

---

## 3. Runtime and entry point

Serves NFR-3, FR-5.

- Skills call one command:
  `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" <subcommand> ...`.
  `-I` ignores `PYTHONPATH` and the current folder, so a file planted next to a
  workbook cannot be imported. `run.py` adds its own folder to `sys.path`.
- `run.py` checks `sys.version_info >= (3, 11)` before importing anything else.
  If older, it prints install guidance (python.org installer or Homebrew) and
  exits with code 3. It never downloads anything.
- Only the standard library is imported. A test scans every `import` in
  `engine/` and fails on any module outside `sys.stdlib_module_names`
  (acceptance 1).

Subcommands. Each prints one JSON object on stdout with counts and file paths,
never cell values.

| Subcommand | Purpose | Requirements |
|---|---|---|
| `inspect <xlsx>` | Schema report | FR-1, FR-5 |
| `map <xlsx> [--mapping f]` | Apply the mapping chain; write a template for unmapped columns | FR-2, FR-3 |
| `build ...` | Full run to the safe summary and output files | FR-6–FR-13, FR-28–FR-42 |
| `render-org --narrative f` | Check the narrative and insert it into the organization file | FR-32, FR-43 |
| `audit-html <html>` | Run the HTML auditor on its own | FR-42 |
| `verify-vendor` | Compare the copied masking tool with its hashes | NFR-4 |

`build` arguments: `--input`, `--as-of`, `--annual-rate`, `--mapping`,
`--survey-identified yes|no`, `--out`, `--state-dir` (where the audit log is
kept; tests point it at a temporary folder, since `-I` ignores environment
variables), and for the HR-only file `--hr-file --purpose "<text>"`. The skill asks the user for the as-of date, the annual
voluntary turnover rate, what the survey promised and, for the HR-only file, the
purpose (FR-46, FR-49).

Exit codes: 0 success, 1 unexpected error, 2 input or mapping error, 3 runtime too old, 4 a safety
check failed (as-of assertion, HTML auditor, narrative check). On code 4 no
output file is left in place: files are written to a temporary name and renamed
only after every check passes.

`build` leaves the organization file without a summary. `render-org` then runs,
in one step on a temporary copy: the narrative checks, insertion, the HTML
auditor, rename into place, and the audit-log line with the final hash. A file
that skipped the auditor can therefore never sit under the final name.

---

## 4. Engine modules

One module per responsibility. Each change has one home.

| Module | Responsibility | Requirements |
|---|---|---|
| `xlsx.py` | Read `.xlsx` with `zipfile` and `xml.etree` | FR-1, FR-5 |
| `schema.py` | Canonical tables, column classes, the fixture mapping | FR-2, FR-4 |
| `mapping.py` | Mapping chain and mapping-file template | FR-2, FR-3 |
| `load.py` | Build typed tables; drop and keep columns by class | FR-4 |
| `cut.py` | As-of cut and its assertions | FR-6, FR-7 |
| `quality.py` | Data quality counts | FR-8 |
| `features.py` | Feature registry and computation | FR-10–FR-13 |
| `model.py` | Load the frozen model; score; bands; probability | FR-28, FR-29, FR-31 |
| `aggregate.py` | Precomputed slices and suppression | FR-33–FR-36, FR-38 |
| `fairness.py` | Flag-rate ratios by protected group | FR-40 |
| `summary.py` | Safe summary JSON | FR-44 |
| `render/` | Organization file, HR-only file, fallback view | FR-32, FR-37–FR-39 |
| `audit_html.py` | Post-build HTML auditor | FR-42 |
| `narrative.py` | Number match and forbidden phrases | FR-43 |
| `auditlog.py` | Append-only audit log | FR-49, FR-50 |
| `limits.py` | Time and token limits | NFR-5 |
| `canonical.py` | Canonical JSON and output hashes | NFR-2 |

Time and randomness are passed in, never read inside the logic: the as-of date
comes from the user, the build time is read once in `run.py` and used only in
the audit log and the HTML header.

---

## 5. Input, mapping and loading

### Reading the workbook (FR-1, FR-5, NFR-6)

- Before parsing, reject any XML part that contains `<!DOCTYPE`; a valid
  `.xlsx` never needs one, and this blocks entity expansion.
- Reject archives whose total uncompressed size exceeds 200 MB or whose
  compression ratio for any member exceeds 100 (judgment values against zip
  bombs).
- Read shared strings, inline strings and numbers; convert date serials using
  the workbook's 1900 or 1904 date system.
- Record hidden and very-hidden sheets and the number of cell comments; exclude
  them from processing and list them in the inspect report.
- Sheet names, column names and cell text are data. Before a header is shown
  to the LLM, control characters are removed and it is cut to 64 characters
  (judgment value); the skill shows header names only inside a fenced block
  labelled as untrusted data.

### Column classes (FR-2, FR-4, FR-12, FR-13)

Every mapped column gets one class. Unmapped columns are dropped.

| Class | Meaning | Fixture examples |
|---|---|---|
| `hard_drop` | Removed at load, never held | resident registration, passport, driver's licence, alien registration numbers; phone, email, address |
| `identifier` | Kept in memory for joins and the HR-only file only | `employee_id`, `name` |
| `audit_only` | Used only by the fairness audit | `sex`, `birth_date`, `age`, `nationality`, `marital_status`, `residence_district`, `sick_days` |
| `aggregate_only` | Used only in suppressed aggregates | survey answers (unless the survey is identified, FR-12) |
| `feature` | May enter features | pay, ratings, promotion results, attendance, leave, training |
| `label` | Research harness only | the exit-label sheet |

`pii-masker` supplies the `hard_drop` detectors: column-name aliases plus value
patterns checked on the text cells of each column in memory. The resident
registration pattern requires six digits that form a valid date, an optional
hyphen, a seventh digit from 1 to 8 and six more digits. A column is dropped
when at least half of its non-empty text cells match a `hard_drop` pattern
(judgment value), even if its name maps to another class. Date and numeric
cells are not tested, so date columns and numeric employee IDs are not dropped
by accident.

Health-related leave types (sick, maternity, parental, family care) are marked
`audit_only` at the row level: those rows never enter a feature
(`scorecard-v1-research-draft.md` section 2).

### Mapping chain (FR-2, FR-3)

1. If the workbook's sheet and column set equals the fixture's, use
   `mapping-fixture.json`.
2. Otherwise match each header against `aliases.json` after normalizing case,
   spaces, underscores and full-width characters. Only exact alias matches
   count; there is no fuzzy matching, so the result is deterministic.
3. Columns still unmapped are written to `mapping-template.json` with their
   sheet, header and row count. The HR user fills in a class and canonical name
   and runs `map` again.
4. Optional: if the user turned it on for an organization that allows it, the
   skill shows the LLM the unmapped header names and asks for a proposal. The
   user confirms each line before it is written to the mapping file.

### Employees on leave (FR-9a)

Rows whose `employment_status` is on leave on the as-of date are removed from
scoring and from every denominator after the quality audit has counted them.

### Employees who object (D31)

`build --exclude-ids <file>` reads a local list of employee IDs whose data must
not be processed. They are removed at load, before any feature, score or
aggregate is computed, so they appear in neither output file. The audit log
records only how many were excluded.

---

## 6. As-of cut and data quality

### Cut rules (FR-6, FR-7)

Each canonical table declares which column dates its rows:

| Table | Dating column | Rule |
|---|---|---|
| attendance (monthly) | `pay_month` | keep months on or before the as-of month |
| performance reviews | `finalized_at`, `status` | keep only final reviews finalized on or before as-of |
| personnel actions | `effective_date` | keep on or before as-of |
| promotion reviews | `decided_at`, `effective_date` | keep rows decided on or before as-of; a later effective date is kept as a known future fact |
| compensation | `effective_from`, `recorded_at`, `effective_to` | keep rows effective and recorded on or before as-of; `effective_to` after as-of is treated as open |
| on-call shifts | `week_start` | keep weeks starting on or before as-of |
| leave requests | `requested_at`, `start_date`, `status` | keep rows requested and starting on or before as-of; only approved rows count as leave used |
| training | `completed_at` | keep on or before as-of |
| survey responses | survey `closed_at` | keep surveys closed on or before as-of |
| employee snapshot | `contract_end_date` | future dates kept (known on the as-of date) |

Before the cut, `cut.py` checks that the snapshot's own `as_of` column, if
present, equals the as-of date the user entered; a mismatch stops the run with
exit code 2. After the cut, `cut.py` asserts that no kept row is dated after as-of, except
the declared future-known columns. A failed assertion stops the run with exit
code 4. No feature may test for the existence of a record cycle after as-of;
the feature registry has no access to dropped rows.

### Quality report (FR-8)

`quality.py` returns counts only: rows dropped per table, the pay-history
anomalies, late leave requests (all and approved), features without contrast or
history, employees on leave, and label disagreements (research only, FR-22).
The raise is taken from rows whose change reason is the regular raise. The
report goes into the safe summary.

---

## 7. Features and the frozen model

### Feature registry (FR-10–FR-13)

`features.py` holds one registry entry per signal: ID, kind (`actionable` or
`context`), required canonical columns, eligibility rule, computing function,
and risk direction. The starting list is S1–S8c in
`scorecard-v1-research-draft.md`. A signal whose columns are missing is skipped
and counted in `signal_coverage`; its eligibility rule (for example "at least 6
months of attendance history") marks a person `not applicable` rather than 0.

Legal baselines: leave use is measured against the statutory entitlement for
the person's tenure; overtime is a change against the person's own baseline,
never a weekly-cap check; ratings use the change between two final cycles.
Survey items are converted to z-scores per item before combining (FR-11).

### Frozen model file (FR-21, FR-31)

The research writes `config/model/scorecard-v1-frozen.json` once. Fields:

| Field | Content |
|---|---|
| `version` | for example `scorecard-v1` |
| `family` | `M0`, `M1`, `M2` or `M3` |
| `horizon_days` | 90 or 180 |
| `features` | IDs, directions, points or weights |
| `na_strategy` | as chosen in the research |
| `calibration_slope` | the frozen slope |
| `survey_variant` | the same fields for the optional survey model, or null |
| `research_attempt` | attempt ID and the hash of the attempt log line |
| `sha256` | hash of the canonical content above |

The model file never changes after it is written. The holdout verdict lives in
a separate file, `config/model/holdout-result.json`, which names the model hash
it judged and holds `passed` or `failed` for the default model and, separately,
the result of the survey variant. `model.py` refuses a model file whose hash
does not match, and a result file that names another hash.

- No result file: `build` runs only with `--dev`, and every page carries a "not
  validated" banner. A release requires a result file.
- Default model `failed`: `build` runs in fallback mode (section 8.4).
- Survey variant: used only when `--survey-identified yes` is given, the variant
  exists and its own holdout result is reported. Otherwise the default model is
  used and the run says so. The variant never decides pass or fail (D18).

M0 is the one family that learns from the company's own data: its weights come
from the first principal component of the company's features at run time, with
directions fixed and negative loadings set to zero
(`d13-preregistration-template.md` section 2). Rules that keep it deterministic
and stable:

- features with zero variance in the company's data are left out of the
  component and listed in the run report;
- power iteration starts from the normalized research weights, stops at a
  change below 1e-10 or after 500 steps, and fixes the sign so that the
  loadings agree with the research weights;
- if fewer than three loadings stay positive after clamping, the run falls back
  to the research weights and says so; the fallback score is standardized the
  same way;
- the M0 score is standardized to mean 0 and standard deviation 1 over the
  company's scored employees before the frozen slope is applied, so the slope
  carries across companies.

The iteration limits and the three-loading floor are judgment values from the
pre-registration template.

---

## 8. Scoring, bands, probability and aggregates

### 8.1 Bands (FR-28)

Bands are assigned over scored employees: High is the top 10%, Medium the next
20%, Low the rest.

**Equal scores at a boundary (D30).** A group of
equal scores that straddles a boundary goes to the lower band, so High never
exceeds 10%; the page states how many people were placed lower because of the
tie. If the highest score alone covers more than 10%, that group is High and a
banner says so. Source: `scorecard-v1-research-draft.md` section 3.

### 8.2 Probability (FR-29)

- The intercept is solved by bisection to 1e-9 so that the mean probability
  over scored employees equals `1 - (1 - r_annual)^(horizon_days / 365)`; the
  slope is the frozen one.
- Shown as a 5-percentage-point bucket (for example "10–15%") next to the band,
  labelled "modelled from the entered turnover rate". The bucket is a rounding
  of the point estimate, not a confidence interval, and the page says so. The
  bucket width is a judgment value. No bare decimal appears anywhere in the
  outputs.

### 8.3 HR-only payload (FR-30, FR-37)

Per person: employee ID and masked name (`mask_name()` from `pii_masker`,
D34: `홍길동` → `홍*동`, never storing raw unmasked names in HTML or payload),
band, probability interval, the one to three drivers with the largest
contribution (ties broken by registry order), each driver's actual value and
date, suggested actions, and team context (team size and team band counts and
shares; unsuppressed in default HR-internal mode per D33, or suppressed under
`--strict-suppress`). Text comes from `phrases.ko.json` by driver ID; code
fills in the values. The product writes no per-person file other than the
HR-only HTML (and canonical payload JSON), so no pseudonym lookup table is ever
created (FR-51); the audit log therefore never records a re-link in v1.

Contract ends (FR-9): the number of fixed-term contracts whose end date falls
within the horizon after as-of is counted separately, never added to risk, and
shown in the key counts of the organization file and the safe summary with the
same suppression. Involuntary exits exist only as labels and appear only in
the research reports.

### 8.4 Fallback mode (FR-31, FR-38)

With a failed model, `model.py` is never called. The organization file shows
only model-free values: overtime change, leave use against entitlement,
position in the pay band, team survey means, each suppressed. The header says
that no model is used.

### 8.5 Aggregates, operational infographics and optional suppression (FR-33–FR-36, D33)

- Slices are precomputed in Python: one dimension (org unit, job family, grade,
  tenure band) and, at division level only, two dimensions, plus operational HR
  infographic blocks (team HR indicator percentile heatmap, 12-month overtime
  trend, latest closed non-health survey dimensions, and band × recent rating
  cross-matrix when ratings are present). The HTML filters switch between
  precomputed slices.
- Default HR-internal visibility (D33): `suppress_aggregates = False`. All
  group counts, band counts (`High`/`Medium`/`Low`), expected exit rates,
  funnel plot teams, driver themes, replacement-cost division rows, and 2D
  cells are shown directly without `k = 5` or complementary suppression. In the
  2D division explorer, structural `0`-employee cells render cleanly as `–`,
  and 1-to-1 degenerate cross-tabs (for example `division × job_family` when
  divisions and job families map 1:1) show a concise notice pointing to the 1D
  division tab instead of a redundant diagonal grid.
- Optional strict sharing mode (`--strict-suppress`, `suppress_aggregates =
  True`): enforces primary suppression (`< 5` people, `10` for free-text
  themes), complementary suppression across 1D/2D rows, columns and hierarchy
  levels (`org -> division -> org_unit`), and `n - c < 5` band protection.
- Funnel plot (FR-36): each scored team (or each team with `n >= 5` under
  `--strict-suppress`) is plotted at its size and expected exit rate with exact
  Poisson-binomial 95% intervals and Spiegelhalter (2005) 95% / 99.8% binomial
  control limits around the organization mean probability.

### 8.6 Fairness audit (FR-40, D33)

The High-band rate is computed per protected group for every FR-13 attribute
present: sex, age band (from `birth_date` or `age`), nationality, marital
status, residence (region level) and health-related leave in the past 12 months
(yes or no). Each group's rate is divided by the rate of the largest group.

- Under default HR-internal mode (`suppress_small_groups = False`), every
  attribute with at least 2 observed groups is reported with counts, ratios,
  and 95% intervals, and any subgroup with `n < 5` carries
  `small_sample_caution = True` (`소표본 n<5 · 해석 주의`). Under
  `--strict-suppress` (`suppress_small_groups = True`), if any subgroup has
  fewer than 5 scored employees the whole attribute is reported as suppressed.
- Each ratio states its direction: above 1 means the group is flagged more
  often (risk of stigma), below 1 means less often (risk of missed support).
- The result goes into the safe summary and the HR-only file, not into the
  organization file.

---

## 9. Research harness

Serves FR-14–FR-22. Runs only on the fixture, by the plugin author.

- **Pre-registration.** `preregistration.json` holds the attempt menu from
  `d13-preregistration-template.md`, the seed and the judgment values. Its hash
  is committed before attempt 1, together with the three holdout hashes. The
  harness refuses to run if either is missing or changed.
- **Attempts.** `run_attempt.py EXP-nn` runs one pre-registered attempt and
  appends one line to `experiments.jsonl`. Each line carries the hash of the
  previous line, so a deleted or edited line is detected. A 13th attempt is
  refused (FR-18).
- **Statistics, standard library only.** AUC with tie-aware DeLong intervals
  (mid-ranks), Brier score, calibration slope by Newton-Raphson logistic
  regression, ridge logistic regression toward the research weights, the first
  principal component by power iteration. Each routine is tested against values
  computed by hand on small examples.
- **Nesting (FR-17).** Every attempt uses the same outer folds, drawn once from
  the pre-registered seed. Each attempt stores its inner-fold results per outer
  fold. `select.py` then applies the pre-registered selection rule (eligibility
  gate, then the tie order M1, M0, M2, M3) inside each outer fold, and scores
  the chosen model on that fold's held-out part. The outer score therefore
  measures the whole procedure, selection included. `select.py` reads the log
  and is not an attempt.

**Choosing the horizon (FR-19, D29).** Choose 180
days if its winning model passes the eligibility gate of the pre-registration;
otherwise choose 90 days if its winner passes; otherwise the research has failed
and v1 ships in fallback mode. Raw AUCs of the two horizons are never compared,
because they measure different outcomes. The user confirms the result before
the holdout run.

---

## 10. Holdout generator and the single test

Serves FR-23–FR-27, acceptance 2 and 3.

- **Blinding.** The generator agent receives only the input schema and
  `research/`. Its working folder is outside the repository. It prints only
  pass or fail for its own AUC check and the three SHA-256 hashes, which are
  committed. Its code, seed and details stay sealed in that folder until the
  holdout run, then are published under `experiments/hr-insight/holdout/`.
- **Headcount.** The holdout is generated before the research, so the frozen
  horizon is not yet known. The realistic workbook is therefore sized for the
  shorter horizon: at least 45 voluntary exits within 90 days among active
  employees, which also gives at least 45 within 180 days. The generator checks
  this count itself; the headcount follows from its own exit rate,
  `N >= ceil(45 / p_90)`. At the fixture's 90-day rate (22 of 186) that is about
  380 employees; at an annual voluntary rate of 15–18% it is roughly 950–1,200.
  With 45 events, the chance of passing at a true AUC of 0.70 is about 99%
  (Hanley-McNeil, computed 2026-12-08). The realistic workbook still contains
  small teams (under 5, and 7–9 people) so that suppression is exercised. The
  two control workbooks use the same size.
- **Single run.** `holdout_run.py` checks the three hashes and the frozen model
  hash, runs the frozen model once on each workbook, writes the result, and
  creates a lock file; a second run is refused. It writes
  `holdout-result.json` (section 7) with the default model's verdict under
  acceptance 2 and, separately, the survey variant's result.

---

## 11. Outputs and checks

### HTML files (FR-32–FR-39, NFR-6)

- One self-contained file each: inline CSS, inline SVG charts, a small inline
  script for filters. Data sits in `<script type="application/json">`; inside
  JSON strings `<`, `>`, `&`, U+2028 and U+2029 are written as `\u003c`,
  `\u003e`, `\u0026`, `\u2028` and `\u2029`, so `</script>` can never appear in
  the data. Every text node is HTML-escaped.
- A Content-Security-Policy meta tag allows no network source:
  `default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';
  img-src data:; object-src 'none'; base-uri 'none'; form-action 'none'`.
- Header of both files: usage limit, data as-of date, model version and status;
  the organization file adds "for internal HR use" (D25); the fallback view adds
  "no model is used".
- Organization file blocks: header and limits; key counts (scored employees,
  on-leave count, band shares, contract ends); the funnel plot with the team table; replacement-cost scenarios; driver
  themes across the organization; the fallback values when in fallback mode;
  the organization summary written by the LLM.
- Replacement cost (FR-36a, D32):
  - Scope: the organization total and each division in the one-dimension
    division slice only. Never teams, other one-dimension slices or
    two-dimension slices, because a small group's amount together with its
    expected exits reveals its average pay. This is stricter than k = 5.
  - Base: Python computes, per shown unit, the sum over scored employees of
    probability times annual salary. A division with fewer than 5 scored
    employees with a salary is hidden, and so is the next-smallest division,
    so the hidden one cannot be recovered from the organization total. The
    HTML auditor checks this again.
  - Missing pay: with no salary column the block is left out with a notice;
    with some salaries missing it shows "M of N employees with salary".
  - Display: the page multiplies the base by 20%, 33% and 100%, each with its
    source (CAP 2012: median 21%, 20% under USD 50k; Work Institute 33%;
    Gallup 0.5–2 times salary), and by a percentage HR types in, clamped to
    0–300%; empty, negative or non-numeric input is ignored. Amounts are
    rounded to KRW 1 million (judgment value).
  - Label: "scenarios over the next N days, modelled from the entered annual
    turnover rate; not a forecast", with N the frozen horizon, so the amount
    is not read as annual.
  - The safe summary does not carry cost, so the LLM's summary has no cost
    figure to quote and the number check stays simple.
  - The fallback view shows no cost.
- No tabular export in v1. If one is added, every cell starting with `=`, `+`,
  `-`, `@`, tab or carriage return is prefixed with an apostrophe (NFR-6).

### HTML auditor (FR-42, D33, D34)

Runs inside `build`, inside `render-org`, and on its own. For the organization
file it fails if any of these holds:

- an external URL in `src`, `href` or CSS `url()`; `fetch`, `XMLHttpRequest`,
  `WebSocket` or `import(` in a script;
- any employee ID or name from the loaded workbook appears in the file;
- a `hard_drop` value (registration number, phone, email or address) appears
  anywhere in the file, or the embedded data holds any `audit_only` field or
  per-person value. Short `audit_only` values such as a sex code are not
  searched for in the page text, because they also occur in ordinary words;
- when `suppression_enabled` is `True` (`--strict-suppress`), an embedded
  aggregate covers fewer than 5 people or can be derived from shown totals
  (re-checked independently of `aggregate.py`);
- a date after as-of appears in the embedded data. The header's build date and
  the declared future-known fields (contract ends) are outside this check.

For the HR-only local file (`audit_hr_html`), it fails if any of these holds:

- an external URL, disallowed tag, inline event handler, or weakened CSP;
- any `hard_drop` PII value (registration number, phone, email, address);
- any raw unmasked employee name (length ≥ 2) from the loaded workbook appears
  anywhere in visible text, attributes, scripts, or embedded JSON (D34).

### Narrative checks (FR-43)

`narrative.py` checks two kinds of LLM text.

- **Organization summary.** Every number is extracted after normalizing commas,
  percent signs and Korean units, and must equal, as a whole value, a number in
  the safe summary or in a short list of fixed constants (the band cut points
  10% and 30%, k = 5, 95%, the horizon, the as-of date). Substring matches do
  not count. Then the text is searched for entries of `forbidden-phrases.json`
  (Korean and English: discipline, rating, pay cut, dismissal, promotion
  exclusion and their variants).
- **Phrase table.** `phrases.ko.json` is written by the LLM while the plugin is
  built, from the driver definitions only, never from data. Before it is
  committed it must pass the forbidden-phrase check, contain no number that is
  not a placeholder, and have exactly one entry per driver and action ID. A test
  re-runs the check, so an edited table cannot ship unchecked.

A failed summary returns exit code 4 and the skill asks the LLM to rewrite once;
a second failure ships the file without a summary (judgment rule). A run that
shipped without a summary does not count as passing the model-swap test
(acceptance 4).

### Engine checks and test fixtures (FR-41, acceptance 1)

- **Band ordering.** On labeled data (research and holdout), the observed exit
  rate of each band, with its interval, must not rise from a higher band to a
  lower one beyond the interval. The check runs in the research harness and in
  `holdout_run.py`; the product has no labels and does not run it.
- **Invariant tests** (stdlib `unittest`): the as-of assertion catches a planted
  late row; suppression hides planted small cells, their complements and
  hierarchy totals; two runs on the same input give the same canonical hashes;
  changing a protected attribute changes no score.
- **Security fixtures** in `plugins/hr-insight/fixtures/synthetic/`, generated
  by a script with no real data: a header that contains an instruction to the
  model (the test asserts that the skill's tool calls are only the expected
  `run.py` subcommands); a cell with `<script>` text (asserted escaped); a cell
  starting with `=` (asserted neutralized if an export exists); a hidden sheet
  and a cell comment (asserted reported and excluded).

### Canonical outputs (NFR-2, acceptance 4)

The safe summary and the HR-only payload are written as canonical JSON (sorted
keys, floats rounded to 6 decimals, UTF-8, no build time). Their SHA-256 hashes
are the values compared across Claude models.

---

## 12. Audit log and usage limits

Serves FR-47–FR-50.

- Location: `~/.local/state/hr-insight/audit.jsonl`, outside the plugin folder,
  because Claude Code replaces the plugin cache on update. Created with mode
  0600.
- One line per build, export or HR-only file: UTC time, OS user name, action,
  stated purpose, input file hash, as-of date, model version and status,
  output hashes, limit warnings, and the hash of the previous line. The plugin
  only appends; it has no delete command (D26).
- The README, both HTML headers and `templates/employee-notice.ko.md` state the
  usage limit and the human review step (FR-47, FR-48).

---

## 13. Cost measurement

Serves NFR-5 and acceptance 5.

- Wall-clock time is measured by `run.py` for every subcommand and checked
  against `limits.json`.
- Tokens are measured on the fixture by running the skills headless with
  `claude -p --output-format json`, whose result reports token usage; the same
  script runs the model-swap test with two model IDs. The 1.5× limits are then
  written to `limits.json`.
- **Spike S1.** Whether an interactive run can read its own token usage
  reliably is not confirmed. Until it is, interactive runs check the time limit
  only, and the README says so.
- Acceptance 5 is checked through the headless script, which reads token counts
  from its own result, and a unit test of `limits.py` that forces a run over a
  limit and asserts the warning and the audit-log line.

---

## 14. Items left out of v1

These came from earlier drafts. They are not part of v1 because the research
menu is pre-registered (D13) and adding signals or views would need new
research or a new decision:

- cycle tags (probation, pre-severance, post-vesting) and a contract-expiry
  tracker with 90, 60 and 30-day windows; contract-end stays a separate count
  (FR-9);
- competing-risk estimates for involuntary exits;
- an action-priority view combining risk, impact and addressability;
- a leakage alert above AUC 0.85 and a label permutation test, which are
  research-harness diagnostics to add if the research needs them.
