# HR Insight — Research & Holdout Experiments (`experiments/hr-insight/`)

> **Status:** Non-shipped research and holdout verification workspace (**D28**).
> **Spec Baseline:** Commit `b4e1da4` on branch `docs/hr-insight-spec`
> (`00-decisions.md`, `01-requirements.md`, `02-design.md`, `03-plan.md`).
> **Runtime:** Python 3.11+ standard library only (**D6**, **D15**, **NFR-3**). Zero third-party imports.

---

## 1. Non-Shipped Status (D28 & AGENTS.md Rule 7)

Under **D28**, this top-level `experiments/hr-insight/` directory is **never packaged or shipped** inside `plugins/hr-insight/`. Claude Code copies an installed plugin whole into its cache, so keeping the research pre-registration, CV harness, append-only attempt log, and post-Step-9 unsealed holdout generator outside `plugins/hr-insight/` ensures users never receive research scripts or validation labels.

Conversely, the research harness imports feature and core math primitives from `plugins/hr-insight/engine/` by path (`02-design.md` §2) so the features and scoring evaluated in research match production identically. Nothing inside `plugins/hr-insight/` may ever reference `../` or import from `experiments/hr-insight/`.

---

## 2. D20 Delivery Order (`research -> holdout -> product`)

Per **D20**, v1 is built in strictly staged gates:

1. **Step 5 — Blinded Holdout Gate (BEFORE Attempt 1):**
   - Freeze `experiments/hr-insight/preregistration.json` (`EXP-01`..`EXP-12`, seed `20260430`, shared outer 5x20 / inner 5 CV, eligibility gate, `M1 > M0 > M2 > M3` tie rule, D29 `180d -> 90d -> fail` horizon rule).
   - A **separate fresh blinded agent** generates `H_realistic.xlsx`, `H_null.xlsx`, and `H_shift.xlsx` in a sealed directory outside the repository using `holdout-generator-brief.md`.
   - Record the `preregistration.json` SHA-256 and the 3 holdout workbook SHA-256 digests in `experiments/hr-insight/holdout-hashes.json` and commit BEFORE `EXP-01` runs (**FR-27**).
2. **Steps 6–7 — D13 Research Loop:**
   - Run up to `12` pre-registered attempts (`EXP-01`..`EXP-12`) on the fixture workbook (`as_of = 2026-04-30`, labels through `2026-10-27`, active employees only per **D24**), appending hash-chained lines to `experiments.jsonl`.
   - Run nested inner-CV selection (`select.py`) and apply **D29** (`180d` if eligible, else `90d` if eligible, else research failure -> fallback mode) without comparing raw AUCs across horizons.
   - Present the D29 result to the user for confirmation, then freeze `plugins/hr-insight/config/model/scorecard-v1-frozen.json` (plus optional `survey_variant` per **D18** if eligible).
3. **Steps 8–9 — One-Shot Holdout Evaluation:**
   - Run `holdout_run.py` **exactly once** against the 3 sealed workbooks, write `plugins/hr-insight/config/model/holdout-result.json`, and create `.holdout.lock` to refuse any second run.
   - Publish the blinded generator code, seed, and oracle verification details into `experiments/hr-insight/holdout/` after Step 9 completes.
4. **Steps 10–14 — Product Build (Full vs. Fallback Mode):**
   - If `H_realistic` passes **Acceptance 2** (`DeLong 95% CI low > 0.50` with zero safety/control failures), ship full v1 mode.
   - If `H_realistic` fails, ship **D20/D21 fallback-only organization view** (model-free suppressed aggregates only; zero individual scores or HR-only file). **Never refit to the holdout** (**D12**).

---

## 3. Blinding Boundary (D17, FR-23)

- **Neither Antigravity nor Claude Code** may write, edit, execute, or inspect the holdout generator or the three holdout `.xlsx` workbooks before Step 9 finishes.
- The user launches a **separate blinded agent in a fresh session** using `experiments/hr-insight/holdout-generator-brief.md`.
- The blinded agent may read **only**:
  - `docs/specs/hr-insight/02-design.md` sections 5–6
  - `docs/specs/hr-insight/01-requirements.md` FR-24–FR-27
  - `docs/specs/hr-insight/research/`
- The blinded agent is **explicitly forbidden** from reading `scorecard-v1-research-draft.md`, `d13-preregistration-template.md`, `preregistration.json`, `experiments.jsonl`, or any fixture workbook.
- Generator source code, PRNG seed, exact `oracle_AUC`, and exact counts remain in the sealed external directory until Step 9 completes.

---

## 4. SHA-256 Lock Discipline & Data Governance

- `canonical_sha256_file(path)` computes the lowercase 64-hex SHA-256 of raw file bytes (matching `shasum -a 256` / `sha256sum`).
- Once the blinded agent outputs the three workbook hashes, record them alongside the `preregistration.json` digest in `experiments/hr-insight/holdout-hashes.json`:

```json
{
  "generated_utc": "2026-12-08T00:00:00Z",
  "preregistration_sha256": "<64-hex-sha256-of-preregistration.json>",
  "holdouts": {
    "H_realistic": "<64-hex-sha256>",
    "H_null": "<64-hex-sha256>",
    "H_shift": "<64-hex-sha256>"
  }
}
```

- `verify_preregistration_lock(prereg_path, hashes_path)` must return `valid == True` before any attempt in `run_attempt.py` executes.
- `experiments.jsonl` is append-only and hash-chained; a 13th attempt is refused (**FR-18**).
- **No real personal data** (`AGENTS.md` rule 5): `.gitignore` excludes `*.xlsx` outside `plugins/hr-insight/fixtures/synthetic/`. Real or fixture workbooks are passed by external path only and never committed.

---

## 5. Harness Tests

Run pure-stdlib unit tests (including schema, lock, AST stdlib-only scan, and hand-verified statistics):

```bash
python3 -m unittest discover -s experiments/hr-insight/harness/tests -v
```
