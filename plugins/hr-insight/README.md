# HR Insight Plugin

Local, deterministic voluntary-turnover risk analysis and HR-internal organization dashboard plugin for Claude Code.

> **Disclaimer:** This documentation and the shipped templates are not legal advice. Deploying organizations must obtain legal counsel review (see [Open Legal Review Items](#open-legal-review-items)) before any production HR deployment. Never commit or pass real personal data inside this repository; repository fixtures are strictly synthetic.

---

## Overview & Skills

`hr-insight` separates deterministic numeric computation from LLM narrative judgment so no personal data or raw spreadsheet cells leave the local machine:

| Skill | Purpose | Reads | Outputs |
|---|---|---|---|
| `hr-risk` | Verifies vendor integrity, inspects `.xlsx` schema, resolves column mappings, runs as-of cutoff & quality audit, computes deterministic scores/bands/probabilities, and suppresses aggregates | `.xlsx` workbook locally via `run.py` (LLM sees schema/counts only) | `safe_summary.json`, organization HTML scaffold, and (only on explicit request with `--purpose`) HR-only local HTML |
| `make_dashboard` | Drafts a supportive Korean organization summary grounded strictly in `safe_summary.json` and runs `render-org` to validate, audit, and finalize the org HTML | `safe_summary.json` **only** (never `.xlsx` or HR-only HTML) | Audited, self-contained organization dashboard HTML |

> **Skill Naming Note:** By explicit user decision, the second skill is named `make_dashboard` (with an underscore). Note that Anthropic's web/API skill uploader convention expects kebab-case (`a-z0-9-`), so packaging environments that enforce strict kebab-case validation would require aliasing or renaming `make_dashboard` if uploaded outside standard Claude Code plugin directories.

---

## Runtime & Installation

- **Python 3.11+ standard library only (`NFR-3`):** Zero third-party packages are used or downloaded. Every invocation runs in isolated mode (`python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" ...`) and checks `sys.version_info >= (3, 11)` before importing other modules, exiting with code `3` and official `python.org` / Homebrew install guidance if older.
- **Self-contained plugin layout (`NFR-4`):** Nothing inside `plugins/hr-insight/` references parent-directory traversal paths. The shared `pii_masker` library lives in `tools/pii-masker/` and is vendored into `plugins/hr-insight/engine/vendor/pii_masker/` with SHA-256 verification.

### Vendor Sync & Verification (`NFR-4`)

From the repository root, synchronize and verify the vendored `pii_masker` copy:

```bash
python3 tools/pii-masker/scripts/sync_to_plugin.py
python3 tools/pii-masker/scripts/sync_to_plugin.py --verify
python3 -I plugins/hr-insight/engine/run.py verify-vendor
```

---

## Usage Limits, Human Review & Scope

1. **Supportive Use Only (`FR-47`, `D14`):** Scores, risk bands (top 10% / next 20% / rest, D30 lower-tie rule), and calibrated probability intervals are for **supportive conversations and workplace improvement only**. They must **never** be used for **discipline, performance ratings, pay decisions, dismissal, or exclusion from promotion** (or any adverse action). This limit is stated in this README, both HTML dashboard headers, and the shipped Korean employee notice template (`templates/employee-notice.ko.md`).
2. **Human Review Step (`FR-48`):** A human HR reviewer makes the final decision on every supportive action. The plugin **never** triggers any automated HR action.
3. **HR-Internal v1 Scope of the Organization File (`D25`):** In v1, the organization HTML dashboard is strictly for **internal HR department use only** (stamped in the dashboard header). Because a local HTML file cannot enforce access control and small teams (7–21 employees) carry indirect identification risk, sharing with line managers or executives is deferred until the open legal review items below are resolved.
4. **Objecting Employees & On-Leave Exclusion (`D24`, `D31`):**
   - Pass `--exclude-ids <file>` to drop objecting employees at load before any feature, score, or aggregate is computed (only the integer excluded count is recorded in the audit log).
   - Employees on leave on the `as_of` date receive no score, band, or probability and are omitted from aggregate denominators.
   - Replacement-cost scenarios (`20%`, `33%`, `100%` of annual salary) appear only for organization and 1D division views in the organization HTML and are excluded from `safe_summary.json` and fallback mode.
5. **Fallback Mode (`D20`, `D21`, `FR-31`):** If `config/model/holdout-result.json` records a `failed` or `halt_release` verdict, scoring is disabled completely: zero individual scores, zero HR-only file, zero replacement cost, and the organization HTML ships model-free suppressed metrics (`overtime`, `leave`, `pay-band`, and team survey means) with a `"no model is used"` header.

---

## Audit Log & Cost Measurement

- **Append-Only Audit Log (`FR-49`, `FR-50`, `D26`):**
  - Stored outside the plugin cache at `~/.local/state/hr-insight/audit.jsonl` (permissions mode `0600`, parent dir `0700`; tests may pass `--state-dir`).
  - Hash-chained (`prev_hash` / `line_hash`), strictly **append-only**, and exposes **no delete or truncate command**.
  - Records UTC timestamp, OS user, action, stated `--purpose` (required when generating the HR-only file), input SHA-256, `as_of` date, model version/status, output hashes, `excluded_objector_count` (count only), and limit warnings.
  - **Retention (marked for legal review):** Entries are kept for **at least 2 years** (deletion after 2 years is the deploying organization's responsibility). This 2-year floor is explicitly **marked for legal review** (Korean PIPA access-log rules distinguish 1-year general logs vs. 2-year retention when sensitive/health-related or unique-identifier data is processed).
- **Cost & Time Limits (`NFR-5`, `D16`) and Spike S1:**
  - `run.py` measures wall-clock runtime on every subcommand against frozen `1.5×` limits in `config/limits.json`, prints warnings, and logs exceedances to `audit.jsonl`.
  - **Spike S1 (resolved):** Empirical probing of the Claude Code CLI confirmed that headless `claude -p --output-format json` (and `--output-format stream-json --verbose`) reliably reports per-run token usage and tool traces, whereas interactive Claude Code sessions expose no reliable per-run token count in local env/CLI flags. Therefore, **interactive runs enforce wall-clock limits only**, while headless validation measures both tokens and wall-clock time (`experiments/hr-insight/cost-report.json`).

---

## Open Legal Review Items

Before deploying HR Insight in a real organization, legal counsel must review and sign off on the open items identified in `docs/specs/hr-insight/research/c-legal-ethics.md` §5 and `01-requirements.md` §9:

1. **PIPA legal basis for the individual view:** Whether processing rests on PIPA Art. 15(1)4 (contract), Art. 15(1)6 (legitimate interest), or separate consent; whether attrition analytics qualifies as Art. 15(3) reasonably related additional use; how the chosen basis affects the Art. 37-2(1) automated-decision refusal right; and what reviewer documentation satisfies PIPA Art. 37-2 / GDPR Art. 22 meaningful human intervention.
2. **Sending data to the model API (PIPA Art. 26 & Art. 28-8):** Although `hr-risk` and `make_dashboard` never send raw cells or identifiers—only opt-in sanitized header names and `k=5` suppressed `safe_summary.json` aggregates—counsel must assess whether API calls constitute entrusted processing (Art. 26) or cross-border transfer (Art. 28-8) and confirm enterprise / zero-data-retention API terms.
3. **EU AI Act open-source maintainer & deployer roles:** Under Regulation (EU) 2024/1689 (Annex III point 4(b), Art. 6(3) profiling rule, Art. 2(12) open-source exception, and Digital Omnibus Reg. (EU) 2026/1744 setting Annex III application to 2 December 2027), clarify the open-source maintainer's status, whether an EU employer running the plugin in-house becomes both provider and deployer of a high-risk AI system, and how deterministic/rule-based scoring interacts with Art. 3(1).
4. **Korea AI Basic Act high-impact AI scope:** Under Korea's AI Basic Act (in force 2026-01-22, Art. 2(4)(사)), determine whether turnover-risk scoring constitutes "high-impact AI" and whether an employer using the tool strictly for internal HR support is an "AI business operator".
5. **Additional deployment counsel checks (`c-legal-ethics.md` §5):** Workers' Participation Act Art. 20(1)14 labour-management council consultation, PIPA Art. 28-2 pseudonymized statistics adequacy review, identified-survey separate consent boundaries, health-adjacent feature exclusions, and US state notice/bias-audit rules (Illinois HB 3773, NYC LL144) if used in those jurisdictions.

---

## Shipped Templates & Tests

- `templates/employee-notice.ko.md` — Adaptable Korean employee disclosure covering supportive purpose, prohibited adverse uses, human review, local privacy protections, and `--exclude-ids` objection / Art. 37-2 explanation-request channel.
- Run packaging and engine tests from the repository root:
  ```bash
  python3 -m unittest discover -s plugins/hr-insight/tests -p 'test_plugin_packaging.py' -v
  python3 -I plugins/hr-insight/engine/run.py verify-vendor
  ```
