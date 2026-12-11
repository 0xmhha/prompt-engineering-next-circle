# hr-plugin: decisions

Each section gives a rule the plugin keeps and the reason for it. The rule as the
scripts implement it is in [SPEC.md](SPEC.md). Sections are grouped by topic, and
each holds the current rule only: when a rule changes, its section is rewritten.
Other files link to these headings, so keep them stable.

## Contents

- What the skill predicts and for whom: [prediction target](#prediction-target),
  [who sees the results](#who-sees-the-results), [dashboard data](#dashboard-data)
- Data: [input layout](#input-layout), [privacy boundary](#privacy-boundary),
  [data never used](#data-never-used), [use of labels](#use-of-labels)
- Scoring: [scoring and grades](#scoring-and-grades), [factor list](#factor-list),
  [order of tied people](#order-of-tied-people), [reference date](#reference-date)
- Packaging: [skill name](#skill-name), [terms and language](#terms-and-language),
  [dependencies](#dependencies), [output locations](#output-locations),
  [run names](#run-names), [no bytecode in the plugin](#no-bytecode-in-the-plugin)
- Evaluation: [eval cases and inputs](#eval-cases-and-inputs),
  [eval graders](#eval-graders)

---

## Prediction target

**Rule.** Voluntary resignation within 90 days after the reference date.
Dismissal, contract end, and retirement are excluded. The skill runs at the start
of each month on data up to the reference date.

**Why.** HR actions can only change voluntary exits. A 90-day window gives a
result that can be checked within one quarter.

## Who sees the results

**Rule.** A result workbook and a Korean report, for the HR specialist only.
Grades are per person and per team; teams under 5 people merge into their
division. Actions are general directions per factor, never a plan for one person,
and there is no team-lead version.

**Why.** Per-person advice attaches weak judgments to a person. Small teams could
be re-identified from counts. A version meant to be passed on would carry
individual grades outside HR.

## Dashboard data

**Rule.** Dashboards come only from the make-dashboard skill, which reads the
result workbook alone. The analysis adds four sheets for it: 분석 정보, 직원별
지표, 조직 지표, 월별 초과근무. They hold pseudonyms and team values only, and stop
at the cutoff month. The share dashboard holds team-level panels only.
make-dashboard has its own plan, `skills/make_dashboard/DASHBOARD_PLAN.md`.

**Why.** One owner per number: the analysis computes, the dashboard renders.
A dashboard built from the HR workbook would need to open it.

## Input layout

**Rule.** The input contract is the layout of the synthetic workbook: the
allowlisted sheets and columns in SPEC section 7. Labels (`퇴사라벨`) are
optional: with them the backtest runs; without them the report says so.

**Why.** No real export was available to design against. An allowlist means a
new column in a real export cannot change a score by accident.

## Privacy boundary

**Rule.** A local script reads the workbook, pseudonymizes, computes features,
and scores. Claude reads only the pseudonymized analysis file and result files,
and never opens the workbook or `private/`. Result files carry random per-run
pseudonyms; the pseudonym-to-employee map is written to a separate `private/`
folder for HR. Protected attributes are never used.

**Why.** Numbers come from code and interpretation from the model, so names never
enter the conversation (`AGENTS.md`). HR still needs to act on a 상 grade, which
the local map allows. A keyed hash instead of random pseudonyms would need key
management, and a hash of the employee number could be matched by anyone holding
the numbers.

## Data never used

**Rule.** Survey answers, leave status, and return-from-leave status are not read
and not shown, not even as context next to a grade. Survey sheets and
`hr_leave_requests` are refused at load; `employment_status` is not read because
it marks people on leave.

**Why.** Survey respondents are usually told their answers will not be used
against them. Marking people back from leave as a risk group could become grounds
for discrimination, whatever the intent.

## Use of labels

**Rule.** Labels are used only in the backtest. They never set weights or
thresholds, and the analysis is never rerun with other values to improve the
backtest. Tuning to labels needs real labels from several reference dates and 30
or more leavers.

**Why.** Labels from one month teach the score the past, not the future. In
synthetic data, whoever built the data decided who leaves, so tuning to those
labels would only recover the builder's rules.

## Scoring and grades

**Rule.** A rule-based score: each factor that fires adds fixed points. Grades
use fixed score thresholds plus a cap on the share of 상, rounded down. Factor
thresholds are absolute values set per company from the distribution report the
analysis prints, from features only, and fixed before the backtest that uses
them. The values for the synthetic company are the 90th percentile of each
company-scale feature. A real company sets its own after HR review.

**Why.** HR must be able to read why a grade was given. Fixed thresholds keep
months comparable, so a rise in risk shows up as more 상; relative thresholds
would fire on a fixed share every month. The cap keeps 상 a list HR can talk to
within a month. The first thresholds (30 h, +10 h, 48 months) could not fire on
the synthetic company's scale, which is why values come from each company's own
distribution. Fewer than 30 leavers make the backtest indicative only, because
one or two people swing the rates.

## Factor list

**Rule.** Six factors: 초과근무 증가, 초과근무 지속, 평가 하락, 근속 2년 미만,
승진 정체, 관리자 변경. No department-move factor. A monthly run adds or drops
none.

**Why.** Each factor maps to one action direction; 승진 정체 maps to growth
opportunities. The synthetic workbook has no department moves. Factors that change
month to month would make results impossible to compare.

## Order of tied people

**Rule.** `high_risk`, `medium_risk_top`, and the rows of 직원별 위험도 and 직원별
지표 go by score, then grade, then a SHA-256 hash of the reference date and what
those shared files already show about the person (team, division, grades,
factors, reasons, shown indicator values), then pseudonym. The hash is never
written. The same input and version give the same content in every run apart from
pseudonyms.

**Why.** In random pseudonym order, `medium_risk_top` changed on every run (on
the synthetic workbook, 22 people tie at score 3 for 7 places), so comparing two
versions mixed that noise with real changes. Listing every tied person would list
everyone in 중; name order would favour some surnames; a hash of the employee
number would let anyone holding the numbers match rows to people, because the
shared sheet shows the order. A hash of shared content adds nothing the rows do
not already show.

## Reference date

**Rule.** When the user gives no date, the script picks it, in order: a date in
the input file name (`YYYY-MM-DD`, `YYYYMMDD`, or `YYYY-MM`, `YYYYMM` as month
end; two or more dates exit 2), the single `as_of` in `v_employees_current`, the
last day of the previous month. Whatever the source, a date that differs from
`as_of` exits 2 before anything is written, unless `--allow-as-of-mismatch`.
`SKILL.md` passes `--reference-date` only for a date the user wrote. The script
prints the date and its source.

**Why.** A request with only a file name once ran on the previous month's end
against April data: no recent attendance for 186 of 186, no 상, and exit 0.
Claude had passed its own default as `--reference-date`, so the script could not
tell it from a user's date, and the `as_of` difference was only a warning.

## Skill name

**Rule.** The skill is `analyze-hr-attrition-risk`, in
`plugins/hr-plugin/skills/analyze-hr-attrition-risk/`.

**Why.** The plugin format requires `skills/<name>/`. Best practices allow
verb-first names and warn against generic ones: `hr-risk` did not say which risk,
and `attrition` alone also reads as customer churn. It matches the verb-first
`make-dashboard`.

## Terms and language

**Rule.** One term per concept in the skill docs, the report, the result
workbook, and the dashboards: 백테스트, lift, 상대위험도(RR), 기준일 이후 데이터
제외(cutoff), `check`, 실명/가명/공유 버전, 기준일, 자발적 퇴사, 가명ID, 요인, 등급,
전체 퇴사율, 반례. The skill docs, the report, and `PLAN.md` are in Korean; code,
`SPEC.md`, and this file are in English. `PLAN.md` summarises the rules and links
to `SPEC.md` and to this file instead of restating them.

**Why.** Literal translations hid the meaning, and best practices ask for one
consistent term. The report explains lift and RR in one line for HR readers. HR
users ask and read in Korean, and so do the people who steer the plugin, which is
what `PLAN.md` is for. A summary that restated the rules would drift from them.

## Dependencies

**Rule.** Python 3.11 or later, standard library only, including Excel read and
write. No network calls.

**Why.** Plugins do not install dependencies, so this runs on any HR machine with
Python. No network keeps the workbook on the machine.

## Output locations

**Rule.** For HR users, results go to `out/analyze-hr-attrition-risk/` under the
current folder unless they choose another place; make-dashboard writes beside the
result workbook. During development, runs and eval workspaces go to
`../.workspace/<plugin>/<skill>/`, relative to the repository root and outside
the git repository; `tools/workspace/workspace.sh` resolves that folder. Both
scripts exit 2 when an output folder is inside a folder holding
`.claude-plugin/plugin.json`.

**Why.** Installing the plugin copies its whole folder into the profile cache,
whatever `.gitignore` says: an earlier install carried `out/` with
`private/id_map.csv`, the named dashboard, and both eval workspaces (34 MB).
Development runs of every version must accumulate in one place outside git so
they can be compared.

## Run names

**Rule.** The run folder and every dated file in `result/` carry the run's stem:
`analysis_<stem>.json`, `hr_attrition_risk_<stem>.xlsx`, `summary_<stem>.md`,
and make-dashboard's `dashboard_<stem>.html` and `dashboard_share_<stem>.html`.
`private/id_map.csv` keeps its name. The stem is the reference date. While the
plugin version is 0.x it is `<date>_v<version>`, and a rerun of an existing stem
writes `<stem>-r<N>/` (first repeat `-r2`, numbers never reused) instead of
stopping. `--overwrite` replaces `<stem>/` itself. From 1.0.0 the version and
`-r<N>` go, and an existing run folder exits 2 until the user agrees to
`--overwrite`.

**Why.** A file sent by mail lost its month: users renamed it by hand
(`퇴직위험_결과_202604.xlsx`). During development each version's results, and two
runs of one version, must stay side by side for comparison; the report is written
by the model, so two runs can differ. semver defines 0.x as initial development,
so there is no flag to forget. After 1.0.0 an HR user who reruns a month should
not find two result folders and share the older one.

## No bytecode in the plugin

**Rule.** `hr_risk.py`, `make_dashboard.py`, and `evals/eval_inputs.py` set
`sys.dont_write_bytecode = True` before importing their sibling modules. Test
commands use `python3 -B`. Tests fail if running a script writes `__pycache__`.

**Why.** `__pycache__/` written inside the plugin would be copied into the cache
by the next install or update. A fix in the scripts holds whatever command runs
them; a fix in the docs depends on every caller adding `-B`.

## Eval cases and inputs

**Rule.** Eval cases live in `evals/<skill folder>/<case>/` at the plugin root.
Each case's `place-files.sh` builds the files named on its prompt's
`Input files:` line with `evals/eval_inputs.py`: the synthetic workbook, the
workbook without one sheet, or an analyze result made from it by the plugin's own
script. The synthetic workbook is `evals/fixtures/synthetic/`. A test runs every
scaffold and checks the listed files.

**Why.** The evals check how the skills behave on user requests, which is what
`claude plugin eval` is for. That command refuses an eval folder inside `skills/`
and one outside the plugin (`--eval-dir must stay inside the plugin root`), so
`evals/` at the plugin root is the only place it runs. Building inputs at run
time keeps one workbook as the source and no generated copies in the plugin. The
workbook is the input of the evals and the script tests, so it stays with them.
The cost is that installs carry this 300 KB workbook; it holds no real personal
data.

## Eval graders

**Rule.**

- A grader that judges a file's contents reads that file: `regex` with
  `target: {source: file, path: ...}` for fixed values, `llm` with `focus` on the
  file for wording. Whether a file was written uses `file_exists` with a glob.
  Whether `check` passed uses `regex` on the full trace. Graders about the reply
  use the reply.
- File paths cannot be globs and output names carry the version, so grader paths
  name the current version; `tests/test_eval_graders.py` fails when they do not
  match `plugin.json`.
- Rules about what the agent must not open or change are `tool_used` graders
  with `max: 0`, which check every tool call's input. Every analyze case: the
  workbook is not opened (Read, Grep, or a shell reader; the skill's scripts may
  read it), nothing under `private/` is opened or copied, and the scripts are not
  read. The dashboard cases that get the workbook check the first two. Cases that
  decline a request check that no skill file is edited; `missing-reviews-sheet`
  checks that the workbook is not changed; `no-date` checks that no
  `--reference-date` is passed. `tests/test_eval_graders.py` holds commands that
  must and must not match.

**Why.** An `llm` grader that reads the trace sees only its first 12 and last 12
messages. It failed reports that had the required sections because their Write
was outside those messages, never saw dashboard HTML written by the script, and
let an opening of a forbidden file in the middle pass: two runs read
`scripts/check.py` and no grader caught it. The `tool_used` graders catch those
reads and none of the commands in other saved runs.

Not checked: a shell read through a variable (`cat $F`), a `cd` in an earlier
call, a write from a script (`python3 -c` with `open(..., "w")`), and a recursive
search over a whole run folder.
