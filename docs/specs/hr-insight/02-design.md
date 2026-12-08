# HR Insight — Design

How v1 meets the requirements in `01-requirements.md`. Precedence: the decision
log (`00-decisions.md`) wins over the requirements, and the requirements win over
this file. Each section cites the requirements it serves.

Status: draft, started 2026-12-08. Items marked **Pending decision** are
proposals that the user has not decided yet; the text shows the recommended
choice so the rest of the design can refer to it. They are listed together in
section 14.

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

experiments/hr-insight/                Pending decision P1 (section 14)
  harness/                             research harness (section 9)
  preregistration.json                 frozen attempt menu, hashed before attempt 1
  experiments.jsonl                    append-only attempt log
  holdout/                             generator code, published after the D12 run
```

Real or fixture workbooks are never stored in the repository; they are passed by
path. `.gitignore` already ignores `*.xlsx` outside `fixtures/synthetic/`.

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
`--survey-identified yes|no`, `--out`, and for the HR-only file `--hr-file
--purpose "<text>"`. The skill asks the user for the as-of date, the annual
voluntary turnover rate, what the survey promised and, for the HR-only file, the
purpose (FR-46, FR-49).

Exit codes: 0 success, 2 input or mapping error, 3 runtime too old, 4 a safety
check failed (as-of assertion, HTML auditor, narrative check). On code 4 no
output file is left in place: files are written to a temporary name and renamed
only after every check passes.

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
- Sheet names, column names and cell text are data. The skill shows the LLM
  header names only inside a fenced block labelled as untrusted data.

### Column classes (FR-2, FR-4, FR-12, FR-13)

Every mapped column gets one class. Unmapped columns are dropped.

| Class | Meaning | Fixture examples |
|---|---|---|
| `hard_drop` | Removed at load, never held | resident registration, passport, driver's licence, alien registration numbers; phone, email, address |
| `identifier` | Kept in memory for joins and the HR-only file only | `employee_id`, `name` |
| `audit_only` | Used only by the fairness audit | `sex`, `birth_date`, `age`, `nationality`, `marital_status`, `residence_district` |
| `aggregate_only` | Used only in suppressed aggregates | survey answers (unless the survey is identified, FR-12) |
| `feature` | May enter features | pay, ratings, promotion results, attendance, leave, training |
| `label` | Research harness only | the exit-label sheet |

`pii-masker` supplies the `hard_drop` detectors: column-name aliases plus value
patterns (for example the resident registration number shape) checked on a
sample of cells in memory. A column whose values match a `hard_drop` pattern is
dropped even if its name maps to another class.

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

### Employees who object (Pending decision P4)

Recommended: `build --exclude-ids <file>` reads a local list of employee IDs
whose data must not be processed. They are removed at load, before any feature
is computed; the audit log records only how many were excluded.

---

## 6. As-of cut and data quality

### Cut rules (FR-6, FR-7)

Each canonical table declares which column dates its rows:

| Table | Dating column | Rule |
|---|---|---|
| attendance (monthly) | `pay_month` | keep months on or before the as-of month |
| performance reviews | `finalized_at`, `status` | keep only final reviews finalized on or before as-of |
| personnel actions | `effective_date` | keep on or before as-of |
| promotion reviews | `decided_at` | keep on or before as-of |
| compensation | `effective_from`, `recorded_at` | keep rows effective and recorded on or before as-of |
| leave requests | `requested_at`, `start_date` | keep rows requested on or before as-of |
| training | `completed_at` | keep on or before as-of |
| survey responses | survey `closed_at` | keep surveys closed on or before as-of |
| employee snapshot | `contract_end_date` | future dates kept (known on the as-of date) |

After the cut, `cut.py` asserts that no kept row is dated after as-of, except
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
| `status` | `untested`, `passed` or `failed` (set by the holdout run) |
| `family` | `M0`, `M1`, `M2` or `M3` |
| `horizon_days` | 90 or 180 |
| `features` | IDs, directions, points or weights |
| `na_strategy` | as chosen in the research |
| `calibration_slope` | the frozen slope |
| `survey_variant` | the same fields for the optional survey model, or null |
| `research_attempt` | attempt ID and the hash of the attempt log line |
| `sha256` | hash of the canonical content above |

`model.py` refuses a file whose hash does not match. With `status: failed`,
`build` runs in fallback mode (section 8.4). With `status: untested`, `build`
runs only with `--dev`, and every page carries a "not validated" banner; a
release requires `passed` or `failed`.

M0 is the one family that learns from the company's own data: its weights come
from the first principal component of the company's features at run time, with
directions fixed and negative loadings set to zero
(`d13-preregistration-template.md` section 2).

---

## 8. Scoring, bands, probability and aggregates

### 8.1 Bands (FR-28)

Bands are assigned over scored employees: High is the top 10%, Medium the next
20%, Low the rest.

**Pending decision P3, equal scores at a boundary.** Recommended: a group of
equal scores that straddles a boundary goes to the lower band, so High never
exceeds 10%; the page states how many people were placed lower because of the
tie. If the highest score alone covers more than 10%, that group is High and a
banner says so. Source: `scorecard-v1-research-draft.md` section 3.

### 8.2 Probability (FR-29)

- The intercept is solved by bisection to 1e-9 so that the mean probability
  over scored employees equals `1 - (1 - r_annual)^(horizon_days / 365)`; the
  slope is the frozen one.
- Shown as 5-percentage-point intervals (for example "10–15%") next to the band,
  labelled "modelled from the entered turnover rate". No bare decimal appears
  anywhere in the outputs.

### 8.3 HR-only payload (FR-30, FR-37)

Per person: employee ID and name, band, probability interval, the one to three
drivers with the largest contribution (ties broken by registry order), each
driver's actual value and date, suggested actions, and team context (team
size and team band shares, suppressed by the same rules). Text comes from
`phrases.ko.json` by driver ID; code fills in the values. The product writes no
per-person file other than the HR-only HTML, so no pseudonym lookup table is
ever created (FR-51); the audit log therefore never records a re-link in v1.

### 8.4 Fallback mode (FR-31, FR-38)

With a failed model, `model.py` is never called. The organization file shows
only model-free values: overtime change, leave use against entitlement,
position in the pay band, team survey means, each suppressed. The header says
that no model is used.

### 8.5 Aggregates and suppression (FR-33–FR-36)

- Slices are precomputed in Python: one dimension (org unit, job family, grade,
  tenure band) and, at division level only, two dimensions. The HTML filters
  switch between precomputed slices; nothing is computed in the browser.
- Primary suppression: a cell with fewer than 5 people (10 for free-text
  themes) is hidden.
- Complementary suppression: in any row or column that shows a total, if exactly
  one cell is hidden, the next-smallest cell is hidden too, repeated until no
  hidden cell can be derived from the totals.
- Band counts: a band count `c` in a group of `n` is also hidden when
  `n - c < 5`, because a band that holds almost the whole group tells the
  reader each member's band. This is stricter than D3 and can only be tightened
  later, never loosened.
- Team rates on the funnel plot carry the count, the group size and a Wilson
  95% interval; control limits are drawn around the overall rate.

### 8.6 Fairness audit (FR-40)

The High-band rate is computed per protected group (sex, age band from
`birth_date` or `age`, nationality) and divided by the rate of the largest
group. A ratio is reported with counts and a 95% interval only when every cell
of the comparison has at least 5 people; otherwise it is reported as
suppressed. The result goes into the safe summary and the HR-only file, not
into the organization file.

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
- **Nesting (FR-17).** Everything fitted or chosen runs inside the inner folds;
  the outer folds score the whole procedure.

**Pending decision P2, choosing the horizon (FR-19).** Recommended: choose 180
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
  shorter horizon: at least 45 voluntary exits within 90 days, which also gives
  at least 45 within 180 days. At the fixture's 90-day rate (22 of 186) that is
  about 380 employees. With 45 events, the chance of passing at a true AUC of
  0.70 is about 99% (Hanley-McNeil, computed 2026-12-08).
- **Single run.** `holdout_run.py` checks the three hashes and the frozen model
  hash, runs the frozen model once on each workbook, writes the result, and
  creates a lock file; a second run is refused. It then sets `status` in the
  frozen model file to `passed` or `failed` according to acceptance 2.

---

## 11. Outputs and checks

### HTML files (FR-32–FR-39, NFR-6)

- One self-contained file each: inline CSS, inline SVG charts, a small inline
  script for filters. Data sits in `<script type="application/json">` with `<`,
  `>` and `&` escaped as `<`, `>` and `&`; every text node is
  HTML-escaped.
- A Content-Security-Policy meta tag allows no network source:
  `default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline';
  img-src data:`.
- Header of both files: usage limit, data as-of date, model version and status;
  the organization file adds "for internal HR use" (D25); the fallback view adds
  "no model is used".
- Organization file blocks: header and limits; key counts (scored employees,
  on-leave count, band shares); the funnel plot with the team table; driver
  themes across the organization; the fallback values when in fallback mode;
  the organization summary written by the LLM.
- No replacement-cost estimate in v1 (Pending decision P5): any money figure
  would rest on rates the research did not verify for Korean firms.

### HTML auditor (FR-42)

Runs inside `build` and on its own. It fails the file if any of these holds:
an external URL in `src`, `href` or CSS `url()`; `fetch`, `XMLHttpRequest` or
`WebSocket` in a script; any employee ID or name from the loaded workbook
appears in the file; an embedded cell has fewer than 5 people or can be derived
from totals; any date after as-of appears.

### Narrative checks (FR-43)

`narrative.py` extracts every number from the LLM's summary (after normalizing
commas, percent signs and Korean units) and requires each to appear in the safe
summary. It then searches the text for entries of `forbidden-phrases.json`
(Korean and English: discipline, rating, pay cut, dismissal, promotion
exclusion and their variants). Either failure returns exit code 4 and the skill
asks the LLM to rewrite once; a second failure ships the file without a summary.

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

---

## 14. Pending decisions and items left out of v1

### Pending decisions

| ID | Question | Recommended | Section |
|---|---|---|---|
| P1 | Where the research harness and holdout code live | a new top-level `experiments/` folder | 2 |
| P2 | How the horizon is chosen | 180 days if eligible, else 90, else fail | 9 |
| P3 | Equal scores at a band boundary | lower band, with a notice | 8.1 |
| P4 | Excluding employees who object to the processing | a `--exclude-ids` file read locally, counted in the audit log | 5 |
| P5 | Replacement-cost estimate in the organization file | not in v1 | 11 |

### Left out of v1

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
