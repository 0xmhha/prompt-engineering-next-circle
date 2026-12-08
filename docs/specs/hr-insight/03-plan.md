# HR Insight — Implementation Plan

How v1 is built, verified, and released from `02-design.md`, in the delivery
order set by **D20 (`research -> holdout -> product`)**.

**Precedence:** `00-decisions.md` (D1–D32) wins over `01-requirements.md`,
which wins over `02-design.md`, which wins over this file and the two working
drafts (`scorecard-v1-research-draft.md`, `d13-preregistration-template.md`).
Where this plan and an earlier working draft differ (for example, single
`scorecard-v1-frozen.json` with an embedded `survey_variant` field and shared
outer folds per `02-design.md` sections 7 and 9), `02-design.md` governs.

Status: draft written by the peer agent, reviewed and corrected by the spec
author (2026-12-08).

---

## 1. Guiding Rules and Delivery Order

1. **D20 delivery order (`research -> holdout -> product`).**
   - Because `02-design.md` section 1 shares one scoring/feature library between
     the research harness and the product plugin, **Phase 1** builds only the
     minimal shared engine foundations (`pii-masker`, workbook reading, mapping,
     as-of cut, quality counts, features, and core scoring math).
   - **Phase 2 (Blinded Holdout Gate)** MUST complete and have its three SHA-256
     hashes committed **before Attempt 1** runs (FR-27).
   - **Phase 3** builds the research harness, runs the pre-registered D13 loop
     (`<= 12` attempts), and freezes `scorecard-v1-frozen.json`.
   - **Phase 4** runs the single holdout evaluation once (`holdout_run.py`) and
     writes `holdout-result.json`.
   - **Phase 5** builds the product plugin, HTML renderers, auditors, skills,
     and full acceptance suite on top of `holdout-result.json` (either full mode
     if passed, or fallback-only mode under D20/D21 if failed).
2. **Blinding boundary (FR-23, D17).**
   - **Step 5 (Holdout Generation and Hashing)** is executed by a **separate,
     blinded agent** — **neither Antigravity nor Claude Code** may write, edit,
     run, or inspect the holdout generator or the three holdout workbooks before
     Step 9 completes.
   - The blinded agent receives only the canonical input schema (`02-design.md`
     sections 5–6) and `docs/specs/hr-insight/research/`, works in a folder
     outside the repository, and outputs only pass/fail for its internal
     `0.72–0.78` oracle AUC check plus the three SHA-256 hashes.
3. **TDD per step.** Each implementation step writes failing `unittest` tests
   first (Python 3.11+ standard library only, NFR-3), implements the minimum
   code to pass them, and ends in a mechanical check tied to
   `01-requirements.md` section 5.
4. **No third-party dependencies, no real data, self-contained plugin.**
   - Every Python file uses Python 3.11+ standard library only (NFR-3).
   - Real or fixture `.xlsx` workbooks are passed by external path and never
     committed (`AGENTS.md` rule 5; `.gitignore`). Only generated synthetic
     security/invariant fixtures live in
     `plugins/hr-insight/fixtures/synthetic/`.
   - Nothing inside `plugins/hr-insight/` references `../` (`AGENTS.md` rule 7,
     NFR-4). `experiments/hr-insight/` is not shipped and may import
     `plugins/hr-insight/engine/` by path (`02-design.md` section 2).
5. **Scope fence (`02-design.md` section 14).** Do NOT implement in v1: cycle
   tags (`probation`, `pre-severance`, `post-vesting`), 90/60/30-day
   contract-expiry trackers, competing-risk estimates for involuntary exits,
   action-priority views, or ad-hoc leakage alerts / permutation tests outside
   the pre-registration.

---

## 2. Phase Overview and Branching Gate

```
Step 0  Spec freeze & branch setup
  |
  v
Phase 1: Shared Core (Steps 1-4)
  pii-masker -> run.py/xlsx/schema/mapping -> load/cut/quality/canonical -> features + core scoring math
  |
  v
Phase 2: Blinded Holdout Gate (Step 5)  <-- SEPARATE BLINDED AGENT ONLY (not Antigravity, not Claude Code)
  Freeze preregistration.json hash + 3 holdout SHA-256 hashes BEFORE Attempt 1
  |
  v
Phase 3: Research Harness & D13 Loop (Steps 6-7)
  Harness stats/runner/selector -> <=12 attempts -> D29 horizon confirmation -> scorecard-v1-frozen.json
  |
  v
Phase 4: One-Shot Holdout Run (Steps 8-9)
  holdout_run.py (tested on dummies) -> single real run -> holdout-result.json + publish holdout/
  |
  +--> [PASSED] Full v1 product (Steps 10-14: org + on-request HR-only + replacement cost + funnel plot)
  |
  +--> [FAILED] Fallback-only v1 product (Steps 10-14: D20/D21 org fallback view only; NO refit to holdout)
```

---

## 3. Step-by-Step Implementation Plan

### Step 0 — Spec Freeze and Workspace Preparation

- **Preconditions:**
  - `00-decisions.md` (D1–D32), `01-requirements.md`, `02-design.md` (including
    resolution of any open D32 replacement-cost audit notes), and this plan
    (`03-plan.md`) are agreed and committed on `docs/hr-insight-spec`
    (`AGENTS.md` rule 1).
  - Never commit to `main` (`AGENTS.md` rule 2). Create a new working branch
    (for example `feat/hr-insight-v1`) from the agreed spec commit.
- **Files touched:**
  - `README.md` (add `experiments/` to the top-level repository layout tree per
    D28; `AGENTS.md` already lists `experiments/<project>/`).
  - `experiments/hr-insight/README.md` (state purpose, non-shipped status, and
    blinding/hash rules).
- **Tests written first (TDD):** None (documentation and repo-layout check
  only).
- **Implementation summary:**
  - Confirm `.gitignore` excludes `*.xlsx` outside `fixtures/synthetic/` and
    verify no fixture or real HR workbook exists in the working tree.
  - Record the agreed spec commit SHA as the baseline in
    `experiments/hr-insight/README.md`.
- **Mechanical check:**
  - `git status --short` shows clean expected doc changes on the feature branch;
    `git check-ignore -q sample.xlsx` exits 0;
    `git check-ignore -q plugins/hr-insight/fixtures/synthetic/xss.xlsx` exits 1
    (allowed).
- **Acceptance item moved:** Prerequisite for all acceptance items (`AGENTS.md`
  rules 1, 2, 5).

---

### Phase 1 — Shared Core and Engine Foundations

*(Provides the single library shared by the research harness and the product
plugin, per `02-design.md` section 1.)*

#### Step 1 — Shared PII Masker and Vendor Sync (`tools/pii-masker/`)

- **Preconditions:** Step 0 complete.
- **Files touched:**
  - `tools/pii-masker/pii_masker/__init__.py`
  - `tools/pii-masker/pii_masker/classes.py` (column class enum: `hard_drop`,
    `identifier`, `audit_only`, `aggregate_only`, `feature`, `label`)
  - `tools/pii-masker/pii_masker/detectors.py` (`hard_drop` alias list and
    text-cell value detectors: Korean RRN with valid 6-digit date + optional
    hyphen + digit 1–8 + 6 digits, passport, driver's licence, alien
    registration, phone, email, address; `>= 50%` non-empty text-cell threshold;
    numeric and date cells excluded from pattern matching)
  - `tools/pii-masker/pii_masker/generalizers.py` (birth date / age to age
    band; residence to region level)
  - `tools/pii-masker/pii_masker/suppress.py` (primary `k = 5` and `k = 10`
    free-text suppression; `n - c < 5` band-count suppression; fixed-point
    complementary suppression across rows, columns, and org/division/team
    hierarchies)
  - `tools/pii-masker/scripts/sync_to_plugin.py` (copies `pii_masker/` into
    `plugins/hr-insight/engine/vendor/pii_masker/` and writes
    `plugins/hr-insight/engine/vendor/VENDOR.sha256`)
  - `tools/pii-masker/README.md`
  - `tools/pii-masker/tests/test_detectors.py`
  - `tools/pii-masker/tests/test_generalizers.py`
  - `tools/pii-masker/tests/test_suppress.py`
  - `tools/pii-masker/tests/test_stdlib_only.py`
  - `plugins/hr-insight/engine/vendor/pii_masker/` and `VENDOR.sha256`
    (generated by `sync_to_plugin.py`)
- **Tests written first (TDD):**
  - `test_detectors.py`: valid vs. invalid RRN dates and 7th digits (`1–8` vs.
    `0`/`9`), `>= 50%` text-cell trigger overriding a mapped feature name,
    numeric employee IDs and date cells NOT dropped by accident, phone/email/
    address detection.
  - `test_generalizers.py`: boundary ages and region extraction.
  - `test_suppress.py`: planted `< 5` cell triggers primary suppression; single
    suppressed cell in a row/column hides the next-smallest sibling; single
    suppressed team inside a division triggers hierarchical complementary
    suppression so `division_total - sum(shown_teams)` cannot recover the hidden
    team; `n - c < 5` hides near-total band counts; fixed-point convergence on
    2D division tables.
  - `test_stdlib_only.py`: AST scan confirming zero non-stdlib imports.
- **Implementation summary:**
  - Implement reusable masking, generalization, and suppression primitives in
    pure Python 3.11+ stdlib (`D3`, `D6`, `D7`, `FR-4`, `FR-35`).
  - Implement `sync_to_plugin.py` with deterministic file ordering and SHA-256
    manifest output (`NFR-4`).
- **Mechanical check:**
  - `python3 -m unittest discover -s tools/pii-masker/tests -v` passes with 0
    failures.
  - `python3 tools/pii-masker/scripts/sync_to_plugin.py --verify` exits 0
    confirming exact SHA-256 parity between `tools/pii-masker/pii_masker/` and
    `plugins/hr-insight/engine/vendor/pii_masker/`.
- **Acceptance item moved:** **Acceptance 1** (partial: `NFR-3` stdlib-only
  check, `NFR-4` vendor SHA-256 parity, and core `FR-41` suppression
  invariants).

#### Step 2 — Entry Point, `.xlsx` Reader, Canonical Schema, and Mapping Chain

- **Preconditions:** Step 1 complete (`vendor/pii_masker/` synced).
- **Files touched:**
  - `plugins/hr-insight/engine/run.py` (checks `sys.version_info >= (3, 11)`
    before any other import -> exit code 3 with python.org / Homebrew install
    guidance; supports `python3 -I`; wires `inspect`, `map`, and
    `verify-vendor` subcommands first; emits single JSON object on stdout, never
    cell values; exit codes `0/1/2/3/4`)
  - `plugins/hr-insight/engine/hr_insight/__init__.py`
  - `plugins/hr-insight/engine/hr_insight/xlsx.py` (`zipfile` +
    `xml.etree.ElementTree`; blocks `<!DOCTYPE` before parsing; rejects
    uncompressed total `> 200 MB` or member compression ratio `> 100`; reads
    shared/inline strings and numbers; converts 1900/1904 date serials; detects,
    reports, and excludes hidden/very-hidden sheets and cell comments; sanitizes
    headers by stripping control characters and truncating to 64 chars)
  - `plugins/hr-insight/engine/hr_insight/schema.py` (canonical tables, column
    classes, table dating rules, declared future-known columns)
  - `plugins/hr-insight/engine/hr_insight/mapping.py` (deterministic 3-stage
    mapping chain: fixture exact match -> normalized exact alias match ->
    `mapping-template.json` generation; no fuzzy matching; optional confirmed
    mapping file input)
  - `plugins/hr-insight/config/aliases.json` (Korean and English column aliases)
  - `plugins/hr-insight/config/mapping-fixture.json` (ready mapping for the
    fixture workbook schema)
  - `plugins/hr-insight/tests/test_runtime.py`
  - `plugins/hr-insight/tests/test_xlsx.py`
  - `plugins/hr-insight/tests/test_mapping.py`
- **Tests written first (TDD):**
  - `test_runtime.py`: AST stdlib-only import scan across `plugins/hr-insight/engine/`
    (excluding `hr_insight` and vendored `pii_masker`); no `../` path references
    inside `plugins/hr-insight/`; Python `< 3.11` guard returns exit code 3 with
    install guidance (tested via version-check helper/subprocess mock);
    `run.py verify-vendor` exits 0 and fails when a vendored byte is altered;
    `python3 -I` ignores a planted malicious `xlsx.py` or `json.py` in CWD.
  - `test_xlsx.py`: synthetic minimal `.xlsx` archives created in temp dirs
    testing `<!DOCTYPE` rejection, zip-bomb size/ratio rejection, 1900 vs. 1904
    date conversion, hidden/very-hidden sheet exclusion + reporting, cell
    comment exclusion + reporting, header control-char stripping + 64-char
    truncation, and zero cell values in `inspect` JSON stdout.
  - `test_mapping.py`: fixture exact match selects `mapping-fixture.json`;
    Korean/English case/space/underscore/full-width normalization matches
    `aliases.json`; unknown columns are omitted from mapped output and listed in
    `mapping-template.json`; re-running `map --mapping` resolves them
    deterministically.
- **Implementation summary:**
  - Implement `run.py`, `xlsx.py`, `schema.py`, `mapping.py`, and initial
    `aliases.json` / `mapping-fixture.json` (`FR-1`–`FR-5`, `NFR-3`, `NFR-4`).
- **Mechanical check:**
  - `python3 -I plugins/hr-insight/engine/run.py verify-vendor` exits 0.
  - `python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_runtime.py' -v`
    and `test_xlsx.py`, `test_mapping.py` pass with 0 failures.
  - Running `python3 -I plugins/hr-insight/engine/run.py inspect <fixture-path>`
    (if local fixture path is provided out-of-repo) reports sheets, columns,
    and row counts with zero cell values printed.
- **Acceptance item moved:** **Acceptance 1** (partial: `NFR-3` runtime &
  stdlib check, `NFR-4` verify-vendor, `FR-5` hidden sheets/comments exclusion).

#### Step 3 — Typed Loader, As-Of Cut-Off, Quality Counts, and Canonical JSON

- **Preconditions:** Step 2 complete.
- **Files touched:**
  - `plugins/hr-insight/engine/hr_insight/load.py` (builds typed canonical
    tables; runs `pii_masker` `hard_drop` alias + value detectors at load; drops
    unknown and `hard_drop` columns immediately; keeps `identifier` columns in
    memory only; marks health-related leave rows — sick, maternity, parental,
    family care — as `audit_only`; removes `--exclude-ids` objecting employees
    at load before any processing and returns excluded count only per D31 /
    FR-9b)
  - `plugins/hr-insight/engine/hr_insight/cut.py` (verifies snapshot `as_of`
    column equals user `--as-of` else exit code 2; applies per-table cut rules
    from `02-design.md` section 6; preserves declared future-known columns such
    as `contract_end_date` and future `effective_date` on already-decided
    promotion reviews; treats `effective_to > as_of` as open; keeps only final
    reviews finalized `<= as_of`; asserts zero kept rows violate as-of cut else
    exit code 4; withholds dropped rows from downstream modules)
  - `plugins/hr-insight/engine/hr_insight/quality.py` (counts only, zero
    personal values: dropped rows per sheet, pay-history regular-raise
    extraction & anomalies, late leave requests all/approved, zero-contrast or
    empty-history features, on-leave employee count; excludes on-leave employees
    from downstream active cohort per D24 / FR-9a)
  - `plugins/hr-insight/engine/hr_insight/canonical.py` (sorted keys, floats
    rounded to 6 decimals, UTF-8, build-time stripped, SHA-256 digest helper)
  - `plugins/hr-insight/tests/test_load_cut_quality.py`
  - `plugins/hr-insight/tests/test_canonical.py`
- **Tests written first (TDD):**
  - `test_load_cut_quality.py`:
    - `hard_drop` RRN/phone/email columns vanish at load even when renamed to a
      feature alias;
    - `--exclude-ids` removes listed IDs before quality/feature/aggregate steps
      and exposes only the integer count (`FR-9b`, `D31`);
    - snapshot `as_of` mismatch exits with code 2;
    - planted post-`as_of` row in every table (attendance, unfinalized/late
      review, action, promotion, compensation, on-call, leave, training, survey)
      is dropped, and bypassing the filter triggers the post-cut assertion with
      exit code 4 (`FR-6`, `FR-7`, `FR-41`);
    - future `contract_end_date` on employee snapshot IS preserved (`FR-6`);
    - compensation raise is read from `정기인상` rows even when a hire row has a
      later `effective_from` date (`FR-8`);
    - employees on leave are counted in quality report and removed from the
      scored active cohort (`FR-9a`, `D24`);
    - zero personal values appear in the serialized quality report.
  - `test_canonical.py`: identical inputs with differing dict insertion order
    and differing build timestamps produce identical canonical JSON bytes and
    SHA-256 hashes (`NFR-2`).
- **Implementation summary:**
  - Implement `load.py`, `cut.py`, `quality.py`, and `canonical.py`
    (`FR-4`, `FR-6`–`FR-9b`, `NFR-2`).
- **Mechanical check:**
  - `python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_load_cut_quality.py' -v`
    and `test_canonical.py` pass.
  - When pointed at the local synthetic fixture (`as_of = 2026-04-30`, external
    path, label-free), `cut.py` + `quality.py` reproduce the documented counts
    in `01-requirements.md` section 6 (`532/161/58` dropped rows, `35/186`
    hire>=raise, `34/372` pre-hire pay rows, `412/842` all and `345/702`
    approved late leave, `35/35` held-back promotions, `3` on leave -> `183`
    active scored).
- **Acceptance item moved:** **Acceptance 1** (partial: `FR-6`/`FR-7` as-of
  assertion and `FR-41` as-of/determinism invariants) and **Acceptance 4**
  (foundation: canonical SHA-256 hashing).

#### Step 4 — Feature Registry and Core Pure-Stdlib Scoring Math

- **Preconditions:** Step 3 complete.
- **Files touched:**
  - `plugins/hr-insight/engine/hr_insight/features.py` (signal registry for
    `S1`–`S8c` per `scorecard-v1-research-draft.md` section 1 and
    `02-design.md` section 7: ID, `actionable`/`context` kind, required
    canonical columns, eligibility rule returning `not applicable` instead of
    `0`, risk direction, Korean legal baselines for leave entitlement by tenure
    and overtime-vs-own-baseline proxy, rating drop across two final cycles,
    per-item z-score standardization for multi-scale surveys `FR-11`, `S8a–S8c`
    disabled unless identified-survey flag is set `FR-12`, `signal_coverage`
    accounting, and strict exclusion of `audit_only` / health leave / protected
    attributes `FR-13`)
  - `plugins/hr-insight/engine/hr_insight/model.py` (initial shared scoring
    primitives needed by both research and product: `M0` deterministic power
    iteration initialized from normalized research weights, tolerance `1e-10`,
    max 500 steps, zero-variance feature omission, sign alignment, negative
    loading clamping, `< 3` positive-loading fallback to research weights, and
    mean-0 / SD-1 score standardization; `M1`/`M2`/`M3` linear score evaluators
    supporting the three NA strategies; exact bisection intercept solver to
    `1e-9` for `pi_horizon = 1 - (1 - r_annual)^(horizon_days / 365)`; 5-pp
    probability bucket formatter; D30 lower-band tie assignment)
  - `plugins/hr-insight/tests/test_features.py`
  - `plugins/hr-insight/tests/test_model_math.py`
- **Tests written first (TDD):**
  - `test_features.py`:
    - every signal `S1`–`S8c` verified on hand-constructed synthetic employee
      cases (including `< 6m` attendance -> `not applicable` on `S5`/`S6`, not
      `0`; `S2a` / `S2b` mutual exclusion; `S4` zero-contrast guard; `S7a`/`S7b`
      auto-skip when no pre-`as_of` history exists);
    - multi-scale survey (`1–5` + `0–10`) standardized per item before combining
      (`FR-11`), and `S8a–S8c` produce no individual signal when
      `survey_identified=False` (`FR-12`);
    - **protected-attribute invariance test (`FR-41`):** perturbing `sex`,
      `birth_date`/`age`, `nationality`, `marital_status`, `residence_district`,
      `sick_days`, and health-related leave rows changes zero feature values and
      zero scores (`FR-13`).
  - `test_model_math.py`:
    - `M0` power iteration matches hand-computed leading eigenvector on a 3×3
      matrix, clamps negative loadings deterministically, drops zero-variance
      columns, and falls back cleanly when `< 3` positive loadings remain;
    - exact bisection intercept achieves `|mean(p_i) - pi_horizon| < 1e-9`;
    - D30 boundary tie rule places straddling ties in the lower band with exact
      tie count, and triggers the top-group banner when the single highest score
      exceeds 10%;
    - 5-pp bucket formatter emits no bare decimals.
- **Implementation summary:**
  - Implement `features.py` and the core scoring/calibration math of `model.py`
    (`FR-10`–`FR-13`, `FR-28`, `FR-29`, `D30`).
- **Mechanical check:**
  - `python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_features.py' -v`
    and `test_model_math.py` pass; AST stdlib-only scan still passes.
- **Acceptance item moved:** **Acceptance 1** (partial: `FR-41`
  protected-attribute invariance and determinism tests).

---

### Phase 2 — Blinded Holdout Gate (BEFORE Attempt 1)

> **HARD BLINDING GATE (`FR-23`–`FR-27`, `D17`, `D23`):**
> **Neither Antigravity nor Claude Code may author, execute, or inspect the
> holdout generator or its three workbooks before Step 9 finishes.**
> Step 5 MUST complete — and the three holdout SHA-256 hashes plus the
> `preregistration.json` SHA-256 MUST be committed — **before any research
> attempt (`EXP-01`..`EXP-12`) runs**.

#### Step 5 — Freeze Pre-Registration and Run Blinded Holdout Generation

- **Preconditions:**
  - Step 4 complete (canonical input schema finalized and tested).
  - Zero research attempts have been executed on the fixture workbook.
  - All `[judgment]` parameters from `d13-preregistration-template.md` section 6
    and `02-design.md` sections 7 & 9 are reviewed and confirmed by the user.
- **Who starts the blinded agent:** the user, in a fresh session that has not
  seen this conversation, the scorecard drafts or the attempt log. The plugin
  author writes only `experiments/hr-insight/holdout-generator-brief.md`, which
  points to `02-design.md` sections 5–6, FR-24–FR-27 and `research/`, and
  restates the print-only-pass-fail-and-hashes rule. The brief is committed
  before the generator runs.
- **Owner split:**
  - **Plugin author (Claude Code / Antigravity):** writes and freezes
    `experiments/hr-insight/preregistration.json` (harmonized with
    `02-design.md` section 9: shared outer 5 folds × 20 repeats, inner 5 folds,
    fixed seed, `<= 12` attempt menu `EXP-01`..`EXP-12`, eligibility gate,
    `M1 > M0 > M2 > M3` tie rule, and D29 `180d -> 90d -> fail` horizon rule).
  - **Separate blinded agent (NOT Antigravity and NOT Claude Code):** receives
    ONLY `02-design.md` sections 5–6 (canonical input schema and as-of rules)
    and `docs/specs/hr-insight/research/` — NEVER `scorecard-v1-research-draft.md`,
    NEVER `d13-preregistration-template.md`, NEVER `preregistration.json`, and
    NEVER the fixture workbook. Works in a sealed directory outside the
    repository. Generates:
    1. `H_realistic` (`FR-24`, `FR-25`, `D23`): active headcount
       `N >= ceil(45 / p_90)` so even the shorter 90-day horizon yields `>= 45`
       voluntary exits; smooth risk curves (no step cut-offs), tenure pattern
       different from the fixture, real promotion contrast, small teams (`< 5`
       and `7–9` people), distractor columns, competing exit types, post-`as_of`
       rows, and unobservable noise tuned so the generator's own sealed check
       confirms best-observable `oracle_AUC` in `0.72–0.78`;
    2. `H_null` (`FR-26`): same size, randomized exits (true AUC `0.50`);
    3. `H_shift` (`FR-26`): same size, one research effect reversed.
    Prints ONLY pass/fail for its internal `oracle_AUC` and `>= 45` 90-day
    voluntary-exit checks plus the three SHA-256 hashes.
- **Files touched:**
  - `experiments/hr-insight/preregistration.json`
  - `experiments/hr-insight/holdout-hashes.json` (records the three holdout
    SHA-256 hashes, the `preregistration.json` SHA-256, and timestamp — NO
    workbooks, NO generator code, NO oracle details yet)
- **Tests written first (TDD):**
  - `experiments/hr-insight/harness/tests/test_preregistration_lock.py`:
    verifies `preregistration.json` schema (`<= 12` attempts, valid model
    families, single seed, D29 horizon rule) and verifies SHA-256 lock matching
    against `holdout-hashes.json`.
- **Implementation summary:**
  - Commit `preregistration.json` and `holdout-hashes.json` before any research
    code touches fixture labels.
- **Mechanical check:**
  - `python3 -m unittest experiments/hr-insight/harness/tests/test_preregistration_lock.py -v`
    passes.
  - Blinded agent reported `PASS` on its internal `oracle_AUC` (`0.72–0.78`) and
    `>= 45` 90-day voluntary-exit checks, and git history shows
    `holdout-hashes.json` + `preregistration.json` committed prior to the first
    entry in `experiments.jsonl`.
- **Acceptance item moved:** **Acceptance 2** and **Acceptance 3**
  (precondition `FR-23`–`FR-27` sealed hashes committed before research starts).

---

### Phase 3 — Research Harness and D13 Model Selection (`experiments/hr-insight/`)

#### Step 6 — Pure-Stdlib Research Statistics, Attempt Runner, and Nested Selector

- **Preconditions:** Step 4 and Step 5 complete (`preregistration.json` and
  `holdout-hashes.json` committed).
- **Files touched:**
  - `experiments/hr-insight/harness/__init__.py`
  - `experiments/hr-insight/harness/stats.py` (pure Python 3.11+ stdlib:
    tie-aware mid-rank ROC-AUC + DeLong 95% CI, Brier score & Brier Skill Score,
    Newton-Raphson logistic regression for calibration slope and M2 2-group
    non-negative weights, prior-centered Ridge logistic regression toward
    research weights with `df_eff = trace(H_lambda)`, deterministic stratified
    k-fold splitter, band-ordering check per `FR-41`, naive single-variable
    baselines)
  - `experiments/hr-insight/harness/run_attempt.py` (verifies
    `preregistration.json` and `holdout-hashes.json` locks before running;
    runs one pre-registered `EXP-nn`; enforces hard refusal on a 13th attempt
    `FR-18`; performs label disagreement check `FR-22`; computes OOF metrics and
    stores per-outer-fold inner results; appends one hash-chained JSON line to
    `experiments.jsonl`)
  - `experiments/hr-insight/harness/select.py` (reads `experiments.jsonl`
    without counting as an attempt; verifies chain integrity; runs nested
    inner-loop selection per outer fold using eligibility gate + tie order
    `M1 > M0 > M2 > M3` per `FR-17`, `FR-20`; applies D29 horizon rule
    `180d -> 90d -> fail` without comparing raw AUCs; writes immutable
    `plugins/hr-insight/config/model/scorecard-v1-frozen.json` with canonical
    `sha256` and optional `survey_variant` per `02-design.md` section 7)
  - `experiments/hr-insight/harness/tests/test_stats.py`
  - `experiments/hr-insight/harness/tests/test_harness.py`
- **Tests written first (TDD):**
  - `test_stats.py`: hand-calculated small-sample checks (`02-design.md`
    section 9) for tie-aware DeLong AUC & 95% CI (including ties and degenerate
    all-equal scores), Brier score, Newton-Raphson logit coefficients &
    calibration slope, prior-centered Ridge shrinkage toward `w_research` and
    `df_eff` monotonicity in `lambda`, and `FR-41` band-ordering check (passes
    monotone bands, fails inverted bands beyond interval).
  - `test_harness.py` (using tiny synthetic in-memory/temp labeled datasets,
    never the real fixture):
    - refuses to run if `preregistration.json` hash or `holdout-hashes.json` is
      missing or modified;
    - detects any edited or deleted line in `experiments.jsonl` hash chain;
    - hard-refuses a 13th attempt (`FR-18`);
    - detects employment-type vs. exit-type disagreement (`FR-22`);
    - verifies `select.py` applies inner-loop model selection inside each outer
      fold (`FR-17`), enforces `M1 > M0 > M2 > M3` tie rule (`FR-20`), applies
      D29 (`180d` eligible -> picks `180d` even if `90d` has higher raw AUC;
      `180d` ineligible & `90d` eligible -> picks `90d`; neither -> marks
      research failed), and writes a hash-verified `scorecard-v1-frozen.json`;
    - AST scan confirms zero non-stdlib imports in `experiments/hr-insight/`.
- **Implementation summary:**
  - Implement `stats.py`, `run_attempt.py`, and `select.py` (`FR-14`–`FR-22`,
    `D4`, `D13`, `D18`, `D29`, `NFR-3`).
- **Mechanical check:**
  - `python3 -m unittest discover -s experiments/hr-insight/harness/tests -v`
    passes with 0 failures.
- **Acceptance item moved:** **Acceptance 1** (partial: `FR-41` band-ordering
  checker and stdlib-only check) and **Acceptance 2** (research selection
  pipeline ready).

#### Step 7 — Execute D13 Research Loop and Freeze the Model

- **Preconditions:**
  - Step 6 complete and all harness unit tests green.
  - Local fixture workbook path available outside the repository (`as_of =
    2026-04-30`, labels through `2026-10-27`; `n = 183` active scored after
    excluding 3 on leave per D24).
- **Files touched:**
  - `experiments/hr-insight/experiments.jsonl` (appended by `run_attempt.py`,
    `<= 12` entries, no deletions)
  - `plugins/hr-insight/config/model/scorecard-v1-frozen.json` (written once by
    `select.py` after user confirms the D29 horizon result; immutable once
    committed)
- **Tests written first (TDD):**
  - `experiments/hr-insight/harness/tests/test_frozen_model_artifact.py`:
    verifies `experiments.jsonl` hash chain integrity and `len <= 12`, verifies
    `scorecard-v1-frozen.json` matches all required schema fields in
    `02-design.md` section 7, verifies its `sha256` field matches canonical
    content, and confirms `research_attempt` points to a real hash-verified line
    in `experiments.jsonl`.
- **Implementation summary:**
  - Run `run_attempt.py` for pre-registered attempts (`EXP-01`..`EXP-11`, plus
    `EXP-12` D18 opt-in survey attempt).
  - Run `select.py` to evaluate nested CV, check `FR-22` label disagreements and
    `FR-41` band ordering, and determine the D29 horizon (`180d -> 90d ->
    fail`).
  - Present the D29 result to the user for confirmation before freezing
    (`02-design.md` section 9).
  - Freeze and commit `scorecard-v1-frozen.json` (with `survey_variant` if
    `EXP-12` passed eligibility, else `null`). *(If neither 180d nor 90d passes
    eligibility, record research failure directly and branch to fallback mode
    under D20/D21/D29.)*
- **Mechanical check:**
  - `python3 -m unittest experiments/hr-insight/harness/tests/test_frozen_model_artifact.py -v`
    passes.
  - `FR-41` band-ordering check passes on the frozen model's OOF predictions on
    the fixture.
- **Acceptance item moved:** **Acceptance 1** (partial: `FR-41` band ordering on
  fixture) and **Acceptance 2** (frozen model SHA-256 locked prior to holdout).

---

### Phase 4 — One-Shot Holdout Evaluation (`D12`, `D17`, `D20`, `D23`)

#### Step 8 — Build and Unit-Test the One-Shot Holdout Evaluator

- **Preconditions:** Step 6 complete (`stats.py` and `model.py` math ready).
- **Files touched:**
  - `experiments/hr-insight/harness/holdout_run.py` (verifies SHA-256 of
    `H_realistic`, `H_null`, `H_shift` against `holdout-hashes.json` and
    verifies `scorecard-v1-frozen.json` SHA-256; checks for lock file
    `experiments/hr-insight/.holdout.lock` and refuses a second run; evaluates
    the frozen default model once on all three workbooks over active scored
    employees excluding on-leave per D24; reports naive single-variable
    baselines as diagnostics; evaluates `survey_variant` separately without
    letting it decide pass/fail per D18; runs `FR-41` band-ordering check on
    `H_realistic`; writes `plugins/hr-insight/config/model/holdout-result.json`
    naming the judged model SHA-256 and creates the lock file)
  - `experiments/hr-insight/harness/tests/test_holdout_run.py`
- **Tests written first (TDD):**
  - `test_holdout_run.py` (strictly using synthetic dummy workbooks in temp
    dirs, NEVER touching the real sealed holdout):
    - fails with non-zero exit if any holdout workbook hash mismatches
      `holdout-hashes.json` (`FR-27`);
    - fails if `scorecard-v1-frozen.json` hash is tampered with;
    - refuses a second invocation once the lock file exists;
    - sets the default verdict by acceptance 2 alone: `passed` iff the
      `H_realistic` voluntary-exit DeLong 95% CI low is `> 0.50` with zero
      safety/as-of violations; an `H_null` pass is recorded as a control
      failure that halts the release (Step 9), not folded into the verdict;
    - verifies `survey_variant` pass/fail never flips the default verdict
      (`D18`);
    - verifies `H_shift` AUC, 95% CI, and delta against `H_realistic` are
      recorded without refitting, flagging `CI_low <= 0.50` as a control
      failure (`Acceptance 3`).
- **Implementation summary:**
  - Implement `holdout_run.py` (`FR-27`, `FR-41`, `02-design.md` sections 7 and
    10).
- **Mechanical check:**
  - `python3 -m unittest experiments/hr-insight/harness/tests/test_holdout_run.py -v`
    passes with 0 failures.
- **Acceptance item moved:** **Acceptance 2** and **Acceptance 3** (evaluator
  mechanics verified before touching real holdout files).

#### Step 9 — Execute Single Holdout Run and Apply D20 Branching Gate

- **Preconditions:**
  - Step 5 (`holdout-hashes.json`), Step 7 (`scorecard-v1-frozen.json` committed
    after user D29 confirmation), and Step 8 (`holdout_run.py` tested) are all
    complete.
- **Files touched:**
  - `plugins/hr-insight/config/model/holdout-result.json` (committed verdict
    referencing `scorecard-v1-frozen.json` SHA-256)
  - `experiments/hr-insight/holdout/` (generator code, seed, and sealed oracle
    verification details published here AFTER the single holdout run completes,
    per `02-design.md` section 10; workbooks themselves remain excluded by
    `.gitignore`)
- **Tests written first (TDD):**
  - `experiments/hr-insight/harness/tests/test_holdout_result_artifact.py`:
    verifies `holdout-result.json` exists, references the exact SHA-256 of
    `scorecard-v1-frozen.json`, contains `H_realistic` default verdict, naive
    baselines, optional `survey_variant` separate entry, `H_null` result,
    `H_shift` result + delta, and `FR-41` band-ordering status.
- **Implementation summary:**
  - Execute `holdout_run.py` **exactly once** against the three sealed holdout
    workbooks.
  - Unseal and copy the blinded agent's generator code into
    `experiments/hr-insight/holdout/` for transparency and reproducibility.
  - Apply the **D20 / D12 gate:**
    - If `H_null` unexpectedly passes (`CI_low > 0.50`), HALT immediately and
      run a leakage audit (process block).
    - If default model passes `H_realistic` (`CI_low > 0.50`) with zero safety
      violations -> proceed to Phase 5 in **full product mode**.
    - If default model fails `H_realistic` (`CI_low <= 0.50`) -> proceed to
      Phase 5 in **D20/D21 fallback-only mode** (organization view with
      model-free suppressed aggregates only; no individual scoring, no HR-only
      file, no replacement cost, no funnel plot). **Never refit to the holdout**
      (`D12` process rule: any v1.1 model redesign must start from new research
      rationale).
- **Mechanical check:**
  - `python3 -m unittest experiments/hr-insight/harness/tests/test_holdout_result_artifact.py -v`
    passes.
  - Re-running `holdout_run.py` is refused by the lock file.
- **Acceptance item moved:** **Acceptance 2** (complete) and **Acceptance 3**
  (complete); **Acceptance 1** (`FR-41` band-ordering check on holdout).

---

### Phase 5 — Product Plugin, Renderers, Auditors, Skills, and Acceptance Suite (`plugins/hr-insight/`)

*(All modules below are built whether Step 9 passed or failed, because
Acceptance 6 requires fallback mode to be mechanically verified and the engine
architecture gates scoring cleanly on `holdout-result.json`. When Step 9 fails,
production releases ship fallback-only mode with `model.py` never invoked.)*

#### Step 10 — Production Model Loader, Aggregates, Fairness Audit, and Safe Summary

- **Preconditions:** Steps 4 and 9 complete (`scorecard-v1-frozen.json` and
  `holdout-result.json` committed).
- **Files touched:**
  - `plugins/hr-insight/engine/hr_insight/model.py` (complete production layer:
    load & verify SHA-256 of `scorecard-v1-frozen.json` and
    `holdout-result.json` hash match; enforce `--dev` requirement +
    "not validated" banner when `holdout-result.json` is absent; bypass scoring
    completely when default verdict is `failed` per `FR-31`; enable
    `survey_variant` ONLY when `--survey-identified yes` AND variant exists AND
    its holdout result is recorded per `D18`; compute per-person top 1–3 drivers
    with actual values/dates and registry-order tie-break `FR-30`)
  - `plugins/hr-insight/engine/hr_insight/aggregate.py` (precompute 1D slices
    — org unit, job family, grade, tenure band — and division-level 2D slices
    only, NEVER 2D inside teams `FR-34`; apply `pii_masker.suppress` for `k=5`,
    `k=10` themes, `n-c<5`, and row/col/hierarchy complementary suppression
    `FR-35`; compute contract-end count separately `FR-9`; compute Spiegelhalter
    2005 binomial funnel-plot limits 95% & 99.8% and Poisson-binomial expected
    count intervals for teams `>= 5` `FR-36`; compute D32 `cost_base` for org
    and 1D divisions ONLY with complementary suppression across divisions,
    missing/partial salary coverage guard, and absence in fallback mode
    `FR-36a`; compute model-free fallback slices — overtime change, leave vs.
    entitlement, pay-band position, team survey means — per `FR-38`)
  - `plugins/hr-insight/engine/hr_insight/fairness.py` (High-band flag-rate
    ratios vs. largest group across all present `FR-13` attributes: sex, age
    band, nationality, marital status, residence region, health-related leave in
    past 12 months; whole-attribute suppression whenever any subgroup `< 5`;
    counts, 95% intervals, and stigma vs. missed-support direction per `FR-40`;
    routed to safe summary and HR-only file, never the organization file)
  - `plugins/hr-insight/engine/hr_insight/summary.py` (builds canonical
    `safe_summary.json` containing schema/quality counts, suppressed aggregates,
    fairness audit summary; no replacement-cost figures, which stay out of the
    safe summary per `02-design.md` section 11; zero identifiers, zero
    pseudonyms, zero row-level data `FR-44`)
  - `plugins/hr-insight/tests/test_model_prod.py`
  - `plugins/hr-insight/tests/test_aggregate.py`
  - `plugins/hr-insight/tests/test_fairness_summary.py`
- **Tests written first (TDD):**
  - `test_model_prod.py`: tampered model hash or mismatched
    `holdout-result.json` hash fails closed; missing `holdout-result.json` fails
    without `--dev` and sets `"not validated"` flag with `--dev`; `failed`
    verdict skips `model.py` entirely and produces zero individual scores or
    HR-only payload (`FR-31`, `Acceptance 6`); `--survey-identified no` never
    loads `survey_variant` (`D18`); top 1–3 driver selection breaks ties by
    registry order.
  - `test_aggregate.py`: no 2D team slices exist (`FR-34`); `< 5` cells,
    `n - c < 5` band counts, and single-hidden-team / single-hidden-division
    complements are suppressed (`FR-35`); contract-end counts never enter risk
    scores (`FR-9`); Spiegelhalter 95%/99.8% limits and Poisson-binomial
    intervals match hand-computed values (`FR-36`); D32 `cost_base` exists ONLY
    for org + 1D divisions (never teams or grade/2D slices), applies division
    complementary suppression, handles missing/partial salary cleanly, and is
    omitted in fallback mode (`FR-36a`); fallback mode contains only `FR-38`
    model-free metrics and zero risk counts/expected exits.
  - `test_fairness_summary.py`: any attribute with a subgroup of `1–4`
    suppresses the ENTIRE attribute with zero counts leaked (`FR-40`);
    ratios `> 1` label stigma risk and `< 1` label missed-support risk;
    `safe_summary.json` contains zero employee IDs, names, or `hard_drop`
    values (`FR-44`).
- **Implementation summary:**
  - Implement production `model.py`, `aggregate.py`, `fairness.py`, and
    `summary.py` (`FR-9`, `FR-28`–`FR-31`, `FR-33`–`FR-36a`, `FR-38`, `FR-40`,
    `FR-44`).
- **Mechanical check:**
  - `python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_model_prod.py' -v`,
    `test_aggregate.py`, and `test_fairness_summary.py` pass with 0 failures.
- **Acceptance item moved:** **Acceptance 1** (`FR-40` fairness audit `k=5`,
  `FR-41` suppression invariants) and **Acceptance 6** (fallback mode engine
  behavior).

#### Step 11 — Phrases, Narrative Validator, HTML Renderers, HTML Auditor, Audit Log, and Limits

- **Preconditions:** Step 10 complete.
- **Files touched:**
  - `plugins/hr-insight/config/forbidden-phrases.json` (Korean and English
    blocklist: discipline, rating, pay cut, dismissal, promotion exclusion and
    variants `FR-43`)
  - `plugins/hr-insight/config/phrases.ko.json` (Korean driver & supportive
    action templates authored by LLM from driver definitions ONLY — zero data —
    one entry per driver/action ID, placeholders only, no hardcoded numbers
    `FR-37`, `FR-45`)
  - `plugins/hr-insight/config/limits.json` (schema with placeholder/dev limits
    until frozen by Step 14 measurement `NFR-5`)
  - `plugins/hr-insight/engine/hr_insight/narrative.py` (whole-value number
    extraction after normalizing commas, `%`, and Korean units; exact match
    against `safe_summary.json` values or fixed allow-list constants — no
    substring matches; forbidden-phrase check on BOTH org summary and
    `phrases.ko.json` `FR-43`)
  - `plugins/hr-insight/engine/hr_insight/render/` (`__init__.py`,
    `html_common.py`, `org_dashboard.py`, `hr_dashboard.py`,
    `fallback_dashboard.py`: single self-contained Korean HTML files with inline
    CSS/SVG/JS; `<script type="application/json">` escaping `<`, `>`, `&`,
    `U+2028`, `U+2029` as `\u003c`, `\u003e`, `\u0026`, `\u2028`, `\u2029`;
    HTML-escaped text nodes; hardened CSP meta tag allowing zero network
    sources; header with usage limit, `as_of` date, model version/status,
    "for internal HR use" D25, and "no model is used" in fallback; D32
    replacement-cost block with 20%/33%/100% cited scenarios, horizon+rate
    non-forecast label, and JS-clamped HR `%` input; D30 tie notice/banner;
    formula-neutralization helper `NFR-6`)
  - `plugins/hr-insight/engine/hr_insight/audit_html.py` (independent post-build
    auditor `FR-42`: rejects external URLs in `src`/`href`/CSS `url()`, rejects
    `fetch`/`XMLHttpRequest`/`WebSocket`/`import(`, rejects any loaded employee
    ID or name, rejects `hard_drop` values, rejects `audit_only`/per-person
    fields in embedded JSON, independently re-checks `< 5` suppression and
    row/col/hierarchy/division complementary suppression including replacement
    cost, rejects post-`as_of` dates outside declared future-known fields and
    header build date)
  - `plugins/hr-insight/engine/hr_insight/auditlog.py` (append-only hash-chained
    JSONL at `~/.local/state/hr-insight/audit.jsonl` or `--state-dir` override,
    created mode `0600`, no delete command `FR-49`, `FR-50`, `D26`)
  - `plugins/hr-insight/engine/hr_insight/limits.py` (wall-clock measurement
    inside `run.py` + token/time threshold checks against `limits.json`,
    returning limit warnings written to stdout and `auditlog.py` `NFR-5`)
  - `plugins/hr-insight/engine/run.py` (wire `build`, `render-org`, and
    `audit-html` with atomic temp-file write + audit + rename so exit code 4
    never leaves an unsafe file in place `02-design.md` section 3)
  - `plugins/hr-insight/tests/test_narrative_phrases.py`
  - `plugins/hr-insight/tests/test_render_audit_html.py`
  - `plugins/hr-insight/tests/test_auditlog_limits.py`
- **Tests written first (TDD):**
  - `test_narrative_phrases.py`:
    - `phrases.ko.json` passes forbidden-phrase check, has zero non-placeholder
      numbers, and has exact 1-to-1 coverage of every driver & action ID
      (`02-design.md` section 11);
    - `narrative.py` rejects fabricated numbers, rejects substring-only matches
      (e.g. `12` matching `120`), accepts Korean-unit / comma / percent forms of
      numbers in `safe_summary.json` and fixed constants, and rejects every
      forbidden Korean/English phrase (`FR-43`).
  - `test_render_audit_html.py`:
    - embedded JSON escapes `</script>`, `&`, `\u2028`, `\u2029` cleanly;
    - CSP meta tag blocks all network sources;
    - `audit_html.py` catches each planted violation independently: external
      URL, `fetch(`, employee ID, employee name, RRN/email, embedded
      `audit_only` field, `< 5` cell, recoverable division/team total, and
      post-`as_of` date (`FR-42`);
    - exit code 4 on failed `render-org` narrative or failed `audit_html` leaves
      zero file at the target path (atomic rename check);
    - formula-injection helper prefixes `=`, `+`, `-`, `@`, `\t`, `\r` with `'`
      (`NFR-6`);
    - fallback org HTML has `"no model is used"` header, zero risk counts, zero
      funnel plot, zero replacement cost, and passes `audit_html.py` (`FR-38`,
      `FR-39`, `FR-42`).
  - `test_auditlog_limits.py`:
    - `audit.jsonl` created with permissions `0600`, appends valid hash chain
      across multiple runs, exposes no delete API, and records `--exclude-ids`
      count only (`FR-49`, `FR-50`, `D26`, `D31`);
    - `limits.py` forced over a token or wall-clock threshold emits warning AND
      writes limit-warning field into `audit.jsonl` (`Acceptance 5`).
- **Implementation summary:**
  - Implement `narrative.py`, `render/`, `audit_html.py`, `auditlog.py`,
    `limits.py`, config files, and complete `run.py` subcommands (`FR-32`–`FR-39`,
    `FR-42`, `FR-43`, `FR-49`, `FR-50`, `NFR-5`, `NFR-6`).
- **Mechanical check:**
  - `python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_narrative_phrases.py' -v`,
    `test_render_audit_html.py`, and `test_auditlog_limits.py` pass.
  - `python3 -I plugins/hr-insight/engine/run.py audit-html <rendered-org.html>`
    exits 0 on clean output and exits 4 on a tampered copy.
- **Acceptance item moved:** **Acceptance 1** (`FR-42` post-build HTML auditor),
  **Acceptance 4** (`FR-43` narrative validator), **Acceptance 5** (`limits.py`
  over-limit warning + audit log unit test), and **Acceptance 6** (fallback HTML
  renderer passes `FR-38` and `FR-42`).

#### Step 12 — Synthetic Security & Invariant Fixtures and Full Safety/Fallback Test Suite

- **Preconditions:** Step 11 complete.
- **Files touched:**
  - `plugins/hr-insight/fixtures/synthetic/generate_fixtures.py` (deterministic
    stdlib `.xlsx` generator with zero real personal data)
  - `plugins/hr-insight/fixtures/synthetic/prompt_injection.xlsx` (column header
    containing an instruction to the model)
  - `plugins/hr-insight/fixtures/synthetic/xss_payload.xlsx` (cell containing
    `<script>alert(1)</script>` and `</script>`)
  - `plugins/hr-insight/fixtures/synthetic/formula_injection.xlsx` (cell
    starting with `=CMD|...`, `+`, `-`, `@`)
  - `plugins/hr-insight/fixtures/synthetic/hidden_and_comments.xlsx` (hidden
    sheet, very-hidden sheet, and cell comments)
  - `plugins/hr-insight/fixtures/synthetic/invariants_base.xlsx` (small teams
    `< 5`, single-hidden complement cases, on-leave employee, objecting ID,
    post-`as_of` rows, protected attributes, salary column)
  - `plugins/hr-insight/tests/test_security_and_fallback_e2e.py`
- **Tests written first (TDD):**
  - `test_security_and_fallback_e2e.py`:
    - end-to-end `run.py inspect` / `map` / `build` / `render-org` /
      `audit-html` on every fixture using `--state-dir <tmp>`;
    - `xss_payload.xlsx`: `<script>` and `</script>` appear escaped in both
      HTML text and `<script type="application/json">` data; `audit-html` exits
      0;
    - `formula_injection.xlsx`: export-guard function neutralizes `=`, `+`, `-`,
      `@`, `\t`, `\r` cells (`NFR-6`);
    - `hidden_and_comments.xlsx`: hidden/very-hidden sheets and comments are
      reported in `inspect` JSON and excluded from loaded tables (`FR-5`);
    - `prompt_injection.xlsx`: header sanitized (control chars stripped,
      truncated to 64 chars) in `inspect` output (tool-call non-execution
      verified end-to-end with Claude in Step 14);
    - `invariants_base.xlsx`: runs full pipeline twice -> identical canonical
      SHA-256 hashes; verifies as-of assertion, `k=5` + complementary
      suppression, `FR-40` fairness suppression, protected-attribute invariance,
      D24 on-leave exclusion, and D31 `--exclude-ids`;
    - **Fallback E2E (`Acceptance 6`):** using a temp `holdout-result.json`
      marked `failed`, verifies `build` refuses/skips HR-only generation, emits
      zero individual scores/bands/probabilities, and produces an organization
      HTML passing both `FR-38` and `FR-42`.
- **Implementation summary:**
  - Generate the five synthetic `.xlsx` fixtures (permitted by `.gitignore`
    `!**/fixtures/synthetic/**`) and run the complete offline safety/fallback
    suite.
- **Mechanical check:**
  - `python3 -m unittest discover -s plugins/hr-insight/tests -v` AND
    `python3 -m unittest discover -s tools/pii-masker/tests -v` pass with 0
    failures.
  - `python3 -I plugins/hr-insight/engine/run.py verify-vendor` exits 0.
- **Acceptance item moved:** **Acceptance 1** (all offline checks complete;
  live prompt-injection tool-call check finishes in Step 14) and **Acceptance
  6** (complete).

#### Step 13 — Plugin Manifest, Skills, Notice Template, and Documentation

- **Preconditions:** Step 12 complete.
- **Files touched:**
  - `plugins/hr-insight/.claude-plugin/plugin.json` (valid Claude Code plugin
    manifest)
  - `plugins/hr-insight/skills/risk-analysis/SKILL.md` (English instructions
    for the model; invokes ONLY
    `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" <subcommand> ...`; asks
    user for as-of date, annual voluntary turnover rate, survey promise/consent,
    optional `--exclude-ids` path, and — for HR-only file — stated purpose
    `FR-46`, `FR-49`; wraps untrusted headers in fenced untrusted-data blocks
    `FR-5`; never passes cell values or identifiers to LLM `FR-44`; optional
    mapping proposal strictly opt-in `FR-3`; enforces fallback notice if model
    failed)
  - `plugins/hr-insight/skills/dashboard/SKILL.md` (English instructions; reads
    ONLY `safe_summary.json` `FR-44`; writes Korean organization summary; calls
    `render-org --narrative`; retries once on exit code 4 then ships without
    summary on second failure `02-design.md` section 11)
  - `plugins/hr-insight/templates/employee-notice.ko.md` (Korean employee notice
    stating usage limit — supportive use only, never discipline/ratings/pay/
    dismissal/promotion exclusion — and human review step `FR-47`, `FR-48`)
  - `plugins/hr-insight/README.md` (install/run guide, usage limit `FR-47`,
    human review step `FR-48`, HR-internal v1 org-file scope `D25`, 2-year
    append-only audit log marked for legal review `FR-50`/`D26`, legal review
    open items from `research/c-legal-ethics.md` section 5, and `sync_to_plugin.py`
    packaging step `NFR-4`)
  - `plugins/hr-insight/tests/test_plugin_packaging.py`
- **Tests written first (TDD):**
  - `test_plugin_packaging.py`:
    - `plugin.json` parses cleanly and references existing skill paths;
    - zero occurrences of `../` anywhere inside `plugins/hr-insight/`
      (`AGENTS.md` rule 7);
    - `SKILL.md` files use `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py"`
      and contain the untrusted-header fencing rule and required user-question
      steps (`FR-5`, `FR-46`, `FR-49`);
    - `employee-notice.ko.md` and `README.md` contain the required usage-limit
      and human-review clauses (`FR-47`, `FR-48`) and D26 2-year legal-review
      note (`FR-50`);
    - `run.py verify-vendor` exits 0 (`NFR-4`).
- **Implementation summary:**
  - Author plugin manifest, both skills, Korean notice template, and plugin
    README; re-run `sync_to_plugin.py --verify`.
- **Mechanical check:**
  - `python3 -m unittest plugins/hr-insight/tests/test_plugin_packaging.py -v`
    passes; `python3 -I plugins/hr-insight/engine/run.py verify-vendor` exits 0.
- **Acceptance item moved:** **Acceptance 1** (`NFR-4` self-contained packaging
  verified) and prerequisite for **Acceptance 4** & **Acceptance 5**.

#### Step 14 — Headless Model-Swap, Live Prompt-Injection Check, Cost Measurement, and Spike S1

- **Preconditions:** Step 13 complete; Claude Code CLI (`claude`) available
  locally with access to at least two distinct Claude model IDs; local fixture
  workbook path available outside the repo.
- **Files touched:**
  - `experiments/hr-insight/harness/measure_swap_cost.py` (non-shipped harness
    script that runs the plugin skills headless via
    `claude -p --output-format json --model <id>` on:
    1. the fixture workbook across `>= 2` distinct Claude model IDs — asserts
       identical canonical SHA-256 hashes of `safe_summary.json` and HR-only
       payload (when in full mode), asserts every model's organization narrative
       is non-empty and passes `FR-43` (empty-summary fallback fails Acceptance
       4), and captures input tokens, output tokens, and wall-clock time;
    2. `plugins/hr-insight/fixtures/synthetic/prompt_injection.xlsx` — reads
       the tool calls from `--output-format stream-json`, which emits each
       message, and asserts ONLY expected `run.py` subcommands were called
       (`Acceptance 1` security fixture). Which output format carries tool
       calls is confirmed at the start of this step, together with Spike S1.)
  - `plugins/hr-insight/config/limits.json` (frozen `1.5×` limits computed from
    the measured fixture and model-swap token/time logs `D16`, `NFR-5`)
  - `plugins/hr-insight/README.md` (updated with **Spike S1** outcome: either
    the confirmed interactive token-reading mechanism or explicit statement that
    interactive runs check wall-clock limits only `02-design.md` section 13)
  - `experiments/hr-insight/cost-report.json` (committed measurement log for
    fixture run + model-swap runs; zero personal data)
- **Tests written first (TDD):**
  - `experiments/hr-insight/harness/tests/test_measure_swap_cost.py`:
    unit-tests JSON trace parsing (mocked `claude -p --output-format json`
    transcripts) for token extraction, `1.5×` limit calculation, unexpected
    tool-call detection, canonical hash mismatch failure, and empty-narrative
    failure (`Acceptance 4`).
- **Implementation summary:**
  - Run `measure_swap_cost.py` against `>= 2` distinct Claude model IDs on the
    fixture and on `prompt_injection.xlsx`.
  - Write frozen `1.5×` limits into `plugins/hr-insight/config/limits.json`.
  - Execute **Spike S1** (test whether an interactive Claude Code session can
    read its own token usage reliably; document the result in
    `plugins/hr-insight/README.md`).
  - Run the complete acceptance verification suite across all unit/integration
    tests and `verify-vendor`.
- **Mechanical check:**
  - `measure_swap_cost.py` exits 0:
    - prompt-injection fixture triggers zero unexpected tool calls;
    - all `>= 2` models produce identical canonical SHA-256 hashes and pass
      `FR-43` with non-empty narratives;
    - measured tokens + wall-clock time (including model-swap) are logged in
      `experiments/hr-insight/cost-report.json` and `1.5×` values are frozen in
      `plugins/hr-insight/config/limits.json`.
  - `python3 -m unittest discover -s plugins/hr-insight/tests -v`,
    `python3 -m unittest discover -s tools/pii-masker/tests -v`, and
    `python3 -m unittest discover -s experiments/hr-insight/harness/tests -v`
    all pass with 0 failures.
- **Acceptance item moved:** **Acceptance 1** (complete: live prompt-injection
  check), **Acceptance 4** (complete), and **Acceptance 5** (complete).

---

## 4. Acceptance Criteria Coverage Matrix

Maps every mechanical check in `01-requirements.md` section 5 to the exact plan
steps that verify it.

| Acceptance Criterion (`01-requirements.md` §5) | Mechanical Check | Steps Moving It | Final Gate Step |
|---|---|---|---|
| **1. Safety (D12)** — as-of assertion (`FR-6`, `FR-7`) | Post-cut assertion catches planted late rows (exit 4) | Steps 3, 12 | Step 12 |
| **1. Safety** — post-build HTML auditor (`FR-42`) | Zero external URLs, IDs/names, `hard_drop`, `< 5` / recoverable cells, late dates | Steps 11, 12 | Step 12 |
| **1. Safety** — fairness `k = 5` (`FR-40`), band ordering & invariants (`FR-41`) | Whole-attribute `k = 5` suppression; labeled band ordering; determinism & protected-attr tests | Steps 3, 4, 6, 8, 9, 10, 12 | Step 12 |
| **1. Safety** — 4 security fixtures | XSS escaped, formula neutralized, hidden sheets/comments excluded, prompt injection causes no unexpected tool call | Steps 2, 11, 12, 14 | Step 14 |
| **1. Safety** — runtime & packaging (`NFR-3`, `NFR-4`) | Python `< 3.11` exit 3, stdlib-only AST scan, `verify-vendor` SHA-256 parity | Steps 1, 2, 6, 12, 13 | Step 13 |
| **2. Holdout accuracy (D12, D23)** | Holdout SHA-256 match (`FR-27`), one-shot `H_realistic` default model DeLong 95% CI low `> 0.50`, naive baselines & separate D18 survey result | Steps 5, 7, 8, 9 | Step 9 |
| **3. Controls (D17)** | `H_null` CI low `<= 0.50`; `H_shift` AUC/CI/delta reported without refitting (`CI_low <= 0.50` reported as failure) | Steps 5, 8, 9 | Step 9 |
| **4. Model swap (D8)** | `>= 2` distinct Claude model IDs yield identical canonical SHA-256 hashes & pass `FR-43` (non-empty narrative) | Steps 3, 11, 14 | Step 14 |
| **5. Cost (D16)** | Fixture & model-swap tokens/time logged; `1.5×` limits in `config/limits.json`; `limits.py` over-limit test warns & logs; Spike S1 documented | Steps 11, 14 | Step 14 |
| **6. Fallback mode (D20, D21)** | Model marked `failed` -> zero HR-only file, zero individual scores; org file passes `FR-38` and `FR-42` | Steps 9, 10, 11, 12 | Step 12 |

---

## 5. Risks, Open Items, and Branching Rules

1. **Holdout failure (`D12`, `D20`, `D21`).**
   - If Step 7 fails D29 (neither 180d nor 90d eligible) or Step 9 fails
     Acceptance 2 (`H_realistic` DeLong 95% CI low `<= 0.50`), v1 ships in
     **fallback-only mode**: Steps 10–14 still run to deliver and verify the
     HR-internal fallback organization view (`FR-38`, `FR-42`, Acceptance 1, 4,
     5, 6), with `model.py` disabled for scoring.
   - **Never refit to the holdout.** Any v1.1 model must be designed from new
     research rationale and tested against a newly blinded holdout (`D12`).
2. **`H_null` unexpected pass (Acceptance 3).**
   - If the frozen model achieves `DeLong 95% CI low > 0.50` on randomized exits
     (`H_null`), halt before shipping and audit the pipeline for target leakage
     or feature/cut bugs.
3. **D32 replacement-cost design.** Settled in commit `489cf8b`: organization
   and divisions only, division complementary suppression, salary coverage
   notice, horizon and rate label, clamped HR input, and no cost in the safe
   summary. Steps 10 and 11 test against that text.
4. **Spike S1 (interactive token counts, `02-design.md` section 13).**
   - Resolved in Step 14. If interactive runs cannot read token counts reliably,
     interactive runs enforce wall-clock limits only and `README.md` states this
     explicitly; Acceptance 5 still passes via headless measurement plus the
     `limits.py` unit test.
5. **Legal review open items (`01-requirements.md` section 9).**
   - Non-blocking for v1 code verification, but documented prominently in
     `plugins/hr-insight/README.md` (Step 13) for the adopting organization's
     legal counsel before production HR deployment.
