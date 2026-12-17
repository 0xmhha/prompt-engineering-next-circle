---
name: make_dashboard
description: Drafts a supportive Korean organization summary grounded strictly in safe_summary.json and runs render-org to validate, audit, and finalize the self-contained organization dashboard HTML. Use when build has already produced safe_summary.json and an organization HTML scaffold and the user asks to write the organization summary or finalize the dashboard, e.g., "조직 대시보드 HTML 만들어줘", "safe_summary.json으로 조직 요약 작성해줘", "최종 조직 리포트 렌더링해줘", "write organization summary and render dashboard", or "finalize org HTML from safe summary". Enforces whole-value number matching, blocks punitive wording, runs the HTML auditor, and applies a single-retry cap on validation failure. Do NOT use for raw .xlsx workbook ingestion, column mapping, individual risk scoring, or HR-only file creation; direct any .xlsx analysis or individual risk requests to hr-risk.
---

# Instructions

Read **only** `safe_summary.json` and run `render-org` via `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py"`. Never open `.xlsx` workbooks or `hr-local-dashboard.html`.

1. **Validate inputs and redirect raw `.xlsx` requests:**
   - Confirm paths to `safe_summary.json` and the organization HTML (`--org-html`) from `build`.
   - If the user provides an `.xlsx` workbook or asks for HR-only individual scores, stop and direct them to `hr-risk`.

2. **Read ONLY `safe_summary.json`:**
   - Inspect `mode`, `as_of_date`, `horizon_days`, `annual_rate`, `key_counts`, `suppressed_slices`, `driver_themes`, `fallback_metrics`, `quality_counts`, and `notices`.

3. **Draft a concise, supportive Korean organization summary:**
   - **Exact whole-value number rule:** Every number, percentage, count, or date in the summary **must** exist verbatim in `safe_summary.json` or in the allowed constants: `10%`, `20%`, `30%`, `70%`, `k=5`, `95%`, `99.8%`, horizon days (`horizon_days`), and as-of date (`as_of_date`). Substring matches fail; never compute derived sums, averages, or differences.
   - **No replacement-cost figures:** Never mention or quote replacement-cost amounts or KRW scenarios (absent from `safe_summary.json`).
   - **No protected-attribute fairness breakdowns:** Do NOT quote `fairness_audit` subgroup counts or protected-attribute breakdowns (sex, age, nationality, marital status, residence, health-related leave) in the organization summary; fairness results belong in the safe summary and HR-only file, not the organization file.
   - **Fallback mode (`mode == "fallback"`):** Summarize only model-free `fallback_metrics` and `quality_counts`; state clearly no risk model is used (`모델 미사용`) and never cite risk bands or expected exits.
   - **Supportive wording only:** Frame insights around onboarding, workload relief, and work environment. Never use forbidden punitive terms (`징계`, `인사평가 반영`, `감봉`, `급여 삭감`, `해고`, `권고사직`, `승진 배제`, `불이익`, `처벌`, `저성과자 분류`, or English equivalents).
   - **Privacy scope:** Note HR-internal v1 use (`인사팀 내부 전용`); if `suppression_enabled` is `true`, mention suppressed groups without estimating hidden counts.

4. **Write the summary to a temp text file and execute `render-org`:**
   ```bash
   python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" render-org \
     --org-html "<org-dashboard.html>" \
     --safe-summary "<safe_summary.json>" \
     --narrative "<temp-narrative.ko.txt>"
   ```
   Pass `--state-dir "<state-dir>"` if specified.

5. **Handle exit code `0` vs `4` with the exact 1-retry rule:**
   - **Exit `0`:** Report the finalized audited HTML path and recap the validated Korean summary.
   - **Exit `4` (first failure):** Inspect JSON errors (`unmatched_numbers`, `forbidden_matches`, `errors`). Rewrite the summary **once**, fixing **only** those cited violations, and re-run `render-org` once.
   - **Exit `4` (second failure):** **Stop retrying immediately.** Inform the user that narrative validation failed twice and the audited organization HTML ships without an LLM summary.

# Guardrails

- **Code computes all numbers:** Never calculate, adjust, or interpolate counts, bands, or probabilities in chat.
- **Read ONLY `safe_summary.json`:** Never inspect `.xlsx` files or `hr-local-dashboard.html`; never output employee IDs or names.
- **Zero replacement-cost quotes:** Never cite or estimate KRW cost figures.
- **No protected-attribute fairness breakdowns in org HTML:** Never quote `fairness_audit` counts or subgroup ratios in the organization summary.
- **Supportive framing and human review:** Zero punitive phrasing; HR staff review and decide every supportive action.
- **Exact 1-retry cap:** Retry `render-org` at most once on exit `4`; on a second exit `4`, stop and ship without an LLM summary.
- **Ask and stop if unsure:** If `safe_summary.json` or `--org-html` path is missing or unclear, ask and stop before running `render-org`.

# Examples

**Example 1 — Finalizing a full-mode organization dashboard**
- **User says:** "`out/safe_summary.json`과 `out/org-dashboard.html`로 한국어 조직 요약을 작성해 최종 대시보드 만들어줘."
- **Actions:** Read `out/safe_summary.json` only; draft supportive Korean text using exact JSON counts, `as_of_date`, `horizon_days`, `10%`, `20%`, `30%`, `70%`, `95%`, and `k=5` notes; save `/tmp/org-narrative.ko.txt`; run `render-org --org-html "out/org-dashboard.html" --safe-summary "out/safe_summary.json" --narrative "/tmp/org-narrative.ko.txt"`.
- **Result:** Exits `0`; outputs the audited self-contained organization HTML with the validated summary.

**Example 2 — Recovering from exit code 4 on single retry (and redirecting raw `.xlsx`)**
- **User says:** "`out/safe_summary.json`으로 조직 요약 넣고 대시보드 렌더링해줘." (First draft includes a derived sum, causing exit `4`.)
- **Actions:** Read `unmatched_numbers` from JSON stdout; rewrite the summary **once** removing that derived number; re-run `render-org`. (If the user instead passed `.xlsx`, stop and redirect to `hr-risk`.)
- **Result:** Second `render-org` exits `0` (or if exit `4` repeats, stops retrying and ships audited HTML without an LLM summary).

# Troubleshooting

- **Error: Missing or invalid input path | Exit Code: `2`**
  - **Cause:** `--safe-summary`, `--org-html`, or `--narrative` missing or invalid JSON.
  - **Recovery Steps:**
    1. Read `error` in JSON stdout.
    2. Verify `safe_summary.json` and org HTML scaffold exist from `hr-risk` `build`.
    3. Re-run `render-org` with valid paths or direct user to `hr-risk` first.

- **Error: Python runtime older than 3.11 | Exit Code: `3`**
  - **Cause:** System `python3` is older than 3.11.
  - **Recovery Steps:**
    1. Relay stderr guidance without auto-downloading anything.
    2. Instruct user to install Python 3.11+ via `https://www.python.org/downloads/` or `brew install python@3.12`.
    3. Re-run `render-org` on Python 3.11+.

- **Error: Narrative validation failure | Exit Code: `4`**
  - **Cause:** Empty summary, number/date absent from `safe_summary.json` (or allowed constants `10%`, `20%`, `30%`, `70%`, `k=5`, `95%`, horizon days, as-of date), or forbidden phrase match.
  - **Recovery Steps:**
    1. Read `unmatched_numbers`, `forbidden_matches`, and `errors` from JSON output.
    2. On the **first** failure, rewrite **once** fixing only cited items and re-run `render-org`.
    3. On a **second** exit `4`, stop retrying and inform user the audited HTML ships without an LLM summary.

- **Error: HTML auditor failure | Exit Code: `4`**
  - **Cause:** `render-org` or `audit-html` flagged external URLs, identifiers, `audit_only` fields, unsuppressed cells (`< 5`), or post-`as_of` dates; atomic write leaves target untouched.
  - **Recovery Steps:**
    1. Inspect `errors` from `render-org` or `python3 -I "${CLAUDE_PLUGIN_ROOT}/engine/run.py" audit-html "<org-dashboard.html>"`.
    2. Do not hand-edit HTML; report the violation and regenerate cleanly via `hr-risk` `build`.

- **Condition: `mode == "fallback"` in `safe_summary.json`**
  - **Cause:** Model validation failed, producing a model-free fallback view.
  - **Recovery Steps:**
    1. Read `fallback_metrics` and `quality_counts` only.
    2. Draft the summary stating no model is used and citing only suppressed model-free metrics.
    3. Run `render-org` normally to attach the audited summary.
