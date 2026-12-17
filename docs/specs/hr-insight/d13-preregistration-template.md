# HR Insight — D13 Pre-Registration Template

> **Status: working draft, subordinate to `00-decisions.md` and `01-requirements.md`** (aligned through `31662c2`: D1–D26).
> Prepared strictly at design level for the pre-registered model comparison
> menu (`M1 / M0 / M2 / M3`, `<= 12` logged attempts, simplest/most stable wins
> ties in order `M1 > M0 > M2 > M3`). Zero fitting has been performed on
> fixture outcomes. Implementation uses **Python 3.11+ standard library only**
> (`D6`, `D15` `cfe989a`; zero NumPy or third-party packages). Every numeric
> choice not grounded in research is explicitly marked **`[judgment]`** and
> collected in Section 6 for user review before execution.

---

## 1. Frozen Boundary & Anti-Leakage Lock (Set Before Attempt #1)

| Field | Locked Setting | Reference |
|---|---|---|
| Training/CV workbook | Synthetic fixture: 186 current employees (**183 active scored; 3 on leave excluded from scoring, bands, probabilities, and denominators per D24 / FR-9a**), features strictly `<= as_of` (`2026-04-30`), voluntary exit labels through `2026-10-27` | `00-decisions.md` D13 (`50dd84b`), D24 (`f8ed94c`); `01-requirements.md` FR-9a, FR-14; `ver:27` |
| Unseen holdout pack (`D17`, `D23`) | **Three workbooks generated and SHA-256 hashed BEFORE Attempt #1** by a blinded independent agent reading only `D5` schema + `research/`: (1) `H_realistic` (primary `D12`/`D23` gate on **voluntary exit within the frozen horizon**; **headcount sized so the frozen horizon yields about 45 voluntary exits** to preserve D12 power — exact headcount set in `02-design.md`; generator internally asserts sealed `oracle_AUC` in `0.72–0.78`, `[judgment]`), (2) `H_null` (randomized exits, true AUC `0.50`; model MUST fail with `CI_low <= 0.50`), (3) `H_shift` (one research effect reversed; diagnostic honest reporting). **Strictly untouched** until frozen winner SHA-256 is committed. | `00-decisions.md` D12, D13, D17 (`23aca3c`), D23 (`ec762e7`); `01-requirements.md` FR-23–FR-27 |
| Runtime & dependencies | Python **3.11+ standard library only** (no NumPy, scikit-learn, pandas, or auto-downloaded interpreters) | `00-decisions.md` D6, D15 (`cfe989a`); `01-requirements.md` NFR-3 |
| Privacy, access & audit governance (`D3`, `D18`, `D25`, `D26`) | `D3` strict allow-list; protected attributes excluded from features (audit-only). Default candidates (`EXP-01..EXP-11`) exclude individual survey answers (`aggregate_only`, `k >= 5`). Exactly **1 reserved attempt (`EXP-12`)** adds individual survey answers to the default winner as a separate opt-in model enabled ONLY when an organization passes the `D3` identified-and-disclosed check. Organization output is HR department only in v1 (`D25`), and append-only audit logs are kept at least 2 years with no auto-deletion (`D26`). | `00-decisions.md` D3 (`9d4aa31`), D18 (`186eb1a`), D25 (`937786c`), D26 (`31662c2`) |
| Fixture-verified ETL & quality rules | Extract `raise_pct` by filtering `change_reason == '정기인상'` (avoids the 35/186 `effective_from` date-inversion quirk in `hr_compensation_history`). Preserve scheduled future `contract_end_date` while dropping post-`as_of` / unfinalized event rows (`FR-6`, `FR-7`). Log counts of dropped post-`as_of` rows (751 in fixture), employees on leave (3 excluded per D24), and metadata anomalies (e.g., regular employees labeled `계약만료` in research harness `FR-22`). | `01-requirements.md` FR-6–FR-9a, FR-22; verified on fixture |
| In-fold preprocessing rule | Feature standardization (mean/SD), peer pay medians, NA neutral values, `M0` PC1 loadings, `M3` `lambda` selection, and calibration slopes are computed **strictly inside each training fold** over active scored employees only (`n = 183`, excluding 3 on leave per D24) — never on the full dataset before splitting | `00-decisions.md` D24; `rA:128, 148` |
| Fixed PRNG seed | Single pre-declared integer seed (`seed = 20260430`, **`[judgment]`**) shared across all candidates for paired fold comparisons | `[judgment]` |
| Attempt cap | Hard cap **`<= 12` pre-registered attempts** (`EXP-01`..`EXP-12`, **`[judgment]`** — no literature source), every run appended to `experiments.jsonl` with no deletions | `00-decisions.md` D4, D13, D18; `[judgment]` |

> **Honest Scope of Nesting (`FR-17` Alignment & Epistemic Caveat):**
> Per `01-requirements.md` FR-17, everything fitted or chosen within the model
> comparison — including `M3`'s ridge penalty and the choice among `M0–M3` —
> runs inside the inner CV loop so the outer loop estimates the whole
> procedure. Even so, cross-attempt decisions (such as horizon selection, NA
> strategy menu, and `EXP-12`) make the fixture CV estimate **optimistic** and
> suitable for selection only. **The single honest out-of-sample accuracy number
> is the one-shot `D12`/`D23` run on `H_realistic`.**

---

## 2. Pre-Registered Candidate Menu (`<= 12` Attempts, `[judgment]` Cap)

Tie-break / simplicity order (`6f2d489`):
**`M1` (fixed research weights + 1 calibration slope) > `M0` (label-free non-negative PC1 loadings from each company's own data + 1 calibration slope) > `M2` (2-group non-negative weights, `P = 2`) > `M3` (prior-centered Ridge, `df_eff <= 2.21`)**.

Starting point for research weights: [`scorecard-v1-research-draft.md`](scorecard-v1-research-draft.md) (`D11` as revised by `D13`).

### `M0` Pure-Stdlib Specification (`D4` `fa24a40`, `6f2d489`, `D6`, `D15`)
- Orient every allowed feature so higher values mean higher risk using pre-fixed `D9` research signs.
- Inside each training fold (or on an unlabeled company's own data at scoring time), standardize each feature to mean 0 / SD 1 and impute missing values with neutral `0.0`.
- Compute the `p × p` sample correlation matrix in pure Python 3.11 stdlib and extract its leading eigenvector `v_1` via deterministic power iteration (initialized with normalized positive research weights `w_research / ||w_research||_2`, tolerance `1e-10`, max 500 iterations, `[judgment]`).
- Fix global sign so `dot(v_1, w_research) >= 0`, then **clamp any negative loadings to `0.0`** (`w_M0 = max(v_1, 0)` renormalized to unit L2 norm) per `6f2d489` (*"`M0`'s weights are kept non-negative"*). Log `m0_pc1_var_explained_pct` and `m0_clamped_negative_features` on every fold.
- Fit 1 logistic calibration slope `b` on the `M0` score inside each training fold for `D2` probability transport (`P_supervised = 1`).

### Pre-Registered Attempt Table (`EXP-01`..`EXP-12`)

| ID | Horizon | Survey Scope | Model | NA Strategy (`D4`) | Within-Attempt CV Spec | Supervised Param / `df_eff` Cap |
|---|---|---|---|---|---|---|
| `EXP-01` | 180d (`E=46`) | Aggregate only (`D3`) | **M1** (Fixed research score + 1-slope) | Unscaled integer sum | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 1 <= 2.21` |
| `EXP-02` | 180d (`E=46`) | Aggregate only (`D3`) | **M1** | Applicable-points normalized | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 1 <= 2.21` |
| `EXP-03` | 180d (`E=46`) | Aggregate only (`D3`) | **M1** | Neutral imputation | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 1 <= 2.21` |
| `EXP-04` | 180d (`E=46`) | Aggregate only (`D3`) | **M0** (Label-free non-negative PC1 + 1-slope) | Standardized + neutral imputation | Stratified 5-fold × 50 repeats (`[judgment]`; PC1 refitted inside each train fold) | `P_sup = 1 <= 2.21` (+ `p` unsupervised loadings) |
| `EXP-05` | 180d (`E=46`) | Aggregate only (`D3`) | **M2** (2-group non-negative `C1, C2`) | Unscaled integer sum | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 2 <= 2.21` |
| `EXP-06` | 180d (`E=46`) | Aggregate only (`D3`) | **M2** (2-group non-negative `C1, C2`) | Applicable-points normalized | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 2 <= 2.21` |
| `EXP-07` | 180d (`E=46`) | Aggregate only (`D3`) | **M2** (2-group non-negative `C1, C2`) | Neutral imputation | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 2 <= 2.21` |
| `EXP-08` | 180d (`E=46`) | Aggregate only (`D3`) | **M3** (Prior-centered Ridge toward `w_research`) | Standardized + neutral imputation | **Nested CV:** Outer 5-fold × 20 repeats, Inner 5-fold over fixed 8-point `lambda` grid `{0.5, 1, 2, 4, 8, 16, 32, 64}` (`[judgment]`) | `mean df_eff <= 2.21` |
| `EXP-09` | 90d (`E=22`) | Aggregate only (`D3`) | **M1** | Pre-selected NA strategy from 180d *(outer-menu choice; see optimism note)* | Stratified 5-fold × 50 repeats (`[judgment]`) | `P = 1 <= 1.67` |
| `EXP-10` | 90d (`E=22`) | Aggregate only (`D3`) | **M0** (Label-free non-negative PC1 + 1-slope) | Standardized + neutral imputation | Stratified 5-fold × 50 repeats (`[judgment]`; PC1 refitted inside each train fold) | `P_sup = 1 <= 1.67` |
| `EXP-11` | 90d (`E=22`) | Aggregate only (`D3`) | **M3** (Prior-centered Ridge) | Standardized + neutral imputation | Same Nested CV (`[judgment]`) | `mean df_eff <= 1.67` |
| `EXP-12` | Frozen horizon | **Identified survey opt-in (`D18`)** | **Default winner + individual survey score** | Same as default winner | Same CV spec as default winner | Same Riley cap as frozen horizon |

*(Notes: `n_scored = 183` active employees in the fixture after excluding 3 employees on leave per D24 / FR-9a; exact event counts inside `n_scored = 183` and the corresponding Riley cap are logged when D13 executes. `M2` at `P = 2` is omitted on 90d because Riley's budget is `~1.67`; `M4` Lasso/stepwise is excluded per `rA:118` and `D1` driver retention. `EXP-12` implements `D18` (`186eb1a`): it never replaces the default model and is frozen separately as an opt-in variant gated on `D3` identified-survey confirmation.)*

---

## 3. Required Out-of-Fold (OOF) Metrics

All metrics are computed strictly on **held-out outer-fold predictions**:

1. **Discrimination:** OOF **ROC-AUC** with tie-aware **DeLong 95% CI** (and stratified bootstrap CI), plus diagnostic naive single-feature baselines (`rA:135, 240`; `D12`).
2. **Probabilistic accuracy:** OOF **Brier Score** (`rA:134`) and Brier Skill Score relative to base-rate climatology.
3. **Calibration:**
   - **Calibration-in-the-large:** `sum(p_oof) / E_obs` (`rA:132`).
   - **OOF Calibration Slope (`s_oof`):** Logistic regression of `y` on out-of-fold linear predictor `LP_oof` (`rA:133, 137`; target `~1.0`, `< 1.0` measures overfitting).
4. **Sign & Factor Stability (`rA:250`, `6f2d489`):**
   - For every supervised fitted weight `w_j`, percentage of outer folds where `w_j` preserves the `D9` research direction (`>= 0`); report `sign_stability_min_pct`.
   - For `M0`, report `m0_pc1_var_explained_pct`, `m0_clamped_negative_features`, `m0_max_feature_energy_share` (max `w_j^2`), and count of features with `w_j > 0.10` across outer folds.
5. **Effective Complexity:** `P_sup` (and `mean` / `max` effective degrees of freedom `df_eff = trace(H_lambda)` across outer folds for `M3`).
6. **Operational Top-Band Utility & Fairness:** Top-10% **Precision@K / Lift@K** with tie-break `[min, expected, max]` range (`rA:136, 180`), plus segregated subgroup flag-rate ratios (`age_band`, `sex`) with `n_g`, `f_g`, and 95% CIs — **computed ONLY where every compared subgroup cell meets `k = 5` (`D3/D7`, `rC:257`); otherwise reported as `"suppressed"`**.

---

## 4. Winner Selection, Tie Rule, Horizon Choice, Freeze, and One-Shot Holdout

1. **Eligibility gate (hard filter):** Disqualify any candidate if:
   - `oof_auc_ci95_low <= 0.50` (fails `D12` minimum signal bar even in CV); or
   - `sign_stability_min_pct < 95%` (`[judgment]`, prevents sign-flipping weights per `rA:250`); or
   - `mean df_eff > Riley budget` (`2.21` for 180d, `1.67` for 90d); or
   - *(For `M0` only)* PC1 collapse/axis-hijack guard fails: single feature takes `> 70%` of L2 loading energy (`max(w_j^2) > 0.70`) or fewer than `3` features retain loading `> 0.10` in `>= 95%` of folds (`[judgment]`).
2. **Simpler/more-stable-wins-ties rule (`M1 > M0 > M2 > M3`, `6f2d489`, `[judgment]`):**
   - Within the same horizon and survey scope (identical outcome labels), a lower-priority eligible model displaces a higher-priority eligible model **only if** across paired outer folds it achieves:
     - `delta_OOF_AUC >= +0.02` (`[judgment]`), **AND**
     - `delta_OOF_Brier <= -0.005` (`[judgment]`), **AND**
     - positive AUC & Brier improvement in `>= 70%` of CV repeats (`[judgment]`).
   - Otherwise, declare a **tie** and keep the higher-priority model (`M1` first, then `M0`, then `M2`, then `M3`).
3. **Horizon choice (180d vs. 90d, per `D2`):**
   - **90-day and 180-day AUCs use different outcome labels and are NOT directly comparable.** Do **not** choose the horizon by comparing which raw AUC is higher.
   - Base the horizon choice strictly on pre-declared structural criteria:
     1. Riley parameter budget margin (`2.21` at `E = 46` vs. `1.67` at `E = 22`),
     2. Slope precision (`SE(b)` for `D2` probability transport and `s_oof` stability), and
     3. Operational HR intervention runway (`D2` / Korean notice & search cycle).
   - Once chosen, the user confirms the horizon so Claude Code records it in `00-decisions.md` before the holdout test.
4. **Freeze winning configs & `D2` slopes (`b_D2`):**
   - Refit the single winning default specification (`EXP-01..EXP-11`) once on the active scored fixture cohort (`n = 183`, `<= 2026-04-30`, excluding 3 on leave per D24).
   - Apply OOF shrinkage `b_D2 = clip(s_oof, 0.0, 1.0) * b_full` (`rA:128`) so transferred real-world probabilities are optimism-corrected, paired with exact bisection intercept solving for `pi_horizon = 1 - (1 - r_annual)^(horizon_days / 365)` (`00-decisions.md` D2 `9ca4672`).
   - Write immutable `scorecard-v1-frozen.json` (plus SHA-256). If `EXP-12` (optional identified-survey variant, `D18`) is eligible, freeze it separately as `scorecard-v1-survey-optin-frozen.json` with its own `b_D2` and SHA-256.
5. **One-shot `D12` / `D17` / `D20` / `D21` / `D23` holdout evaluation:**
   - Verify SHA-256 hashes of all three pre-D13 holdout workbooks first (`FR-27`), then run the frozen default model **once** against them (excluding on-leave employees per D24):
     - **`H_realistic` (primary `D12` / `D23` pass/fail gate):** headcount sized so the **frozen horizon** yields about 45 voluntary exits (preserving D12 power; exact headcount set in `02-design.md`). Must pass zero safety violations + **voluntary exit within the frozen horizon** DeLong 95% CI lower bound `> 0.50`. *(The optional `D18` survey variant is evaluated and reported separately with its own calibration and does not decide pass or fail.)*
     - **`H_null` (negative control):** must FAIL (`DeLong 95% CI lower bound <= 0.50`); unexpected pass triggers a blocking leakage audit.
     - **`H_shift` (adversarial diagnostic):** report observed AUC, 95% CI, and change against `H_realistic` without refitting; report `CI_low <= 0.50` as a failure.
   - **Staged release & governance consequences (`D20`, `D21`, `D25`, `D26`):** if the default model fails `H_realistic`, no individual scores or HR-only file are produced; only the **HR-internal fallback organization view (`D25`) showing model-free suppressed aggregates (`D21`, FR-38)** ships, with append-only audit logs kept at least 2 years (`D26`). `v1.1` is redesigned from research rationale rather than refitting to holdout (`D12`).

---

## 5. Append-Only Attempt Log Schema (`experiments.jsonl`)

Every attempt (`EXP-01`..`EXP-12`) appends one JSON object containing:

```json
{
  "attempt_id": "EXP-01",
  "timestamp_utc": "2026-12-08T00:00:00Z",
  "git_commit": "<sha>",
  "python_version": "3.11.x",
  "seed": 20260430,
  "horizon_days": 180,
  "n_active_scored": 183,
  "n_on_leave_excluded": 3,
  "survey_mode": "aggregate_only",
  "model_family": "M1",
  "na_strategy": "unscaled_integer",
  "feature_config_sha256": "<sha256>",
  "d17_holdout_sha256s": {
    "H_realistic": "<pre-D13-sha256>",
    "H_null": "<pre-D13-sha256>",
    "H_shift": "<pre-D13-sha256>"
  },
  "cv_spec": "stratified_5fold_x50",
  "lambda_median": null,
  "df_eff_mean": 1.0,
  "oof_auc": null,
  "oof_auc_ci95": [null, null],
  "oof_brier": null,
  "oof_cal_in_large": null,
  "oof_cal_slope": null,
  "sign_stability_min_pct": 100.0,
  "m0_pc1_var_explained_pct": null,
  "m0_clamped_negative_features": [],
  "m0_max_feature_energy_share": null,
  "p_at_top10_range": [null, null, null],
  "fairness_ratios": {"age_band": "suppressed_if_any_cell_lt_5", "sex": null},
  "eligible": true,
  "notes": ""
}
```

---

## 6. Consolidated `[judgment]` Values for User Review Before Running D13

| Parameter | Proposed `[judgment]` Value | Purpose |
|---|---|---|
| Attempt cap | `<= 12` logged attempts (`EXP-01..12`) | Bounds outer-menu selection optimism (`D4/D13/D18`) |
| Fixed PRNG seed | `20260430` | Reproducible paired fold splits |
| CV repeat counts | `5-fold × 50` (`M1/M0/M2`), `outer 5×20 / inner 5` (`M3`) | Stable OOF estimates in pure Python 3.11 stdlib |
| `M0` power iteration & collapse guard | Tol `1e-10`, max `500` iters; disqualify if `max(w_j^2) > 0.70` or `< 3` features `> 0.10` in `< 95%` of folds | Prevents single-feature PC1 axis-hijacking while remaining stdlib-only |
| `M3` `lambda` grid | `{0.5, 1, 2, 4, 8, 16, 32, 64}` | Covers strong-prior to light-shrinkage regime |
| Sign-stability floor | `>= 95%` of outer folds preserving research sign | Blocks unstable sign-flipping weights (`rA:250`) |
| Tie-break superiority margin | `delta_AUC >= +0.02`, `delta_Brier <= -0.005`, consistent in `>= 70%` of repeats | Enforces `M1 > M0 > M2 > M3` on tiny CV gaps |
| `D17` / `D23` holdout sizing & `oracle_AUC` | `H_realistic` headcount sized for ~45 voluntary exits in frozen horizon (exact `N` set in `02-design.md`, e.g., ~380 at 90d fixture rate); internal sealed `oracle_AUC` in `0.72–0.78` (`research/README.md` finding 1) | Preserves ~98–99% D12 power at true AUC `0.70` regardless of frozen horizon while preventing tautological (`~0.95`) or impossible-noise (`~0.55`) holdouts |
