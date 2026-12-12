# hr-signal: Implementation plan

| Item | Value |
|---|---|
| Status | Agreed on 2026-12-12. Steps 1 to 6 done (unit tests pass). Step 7: first round on 0.1.0 failed C-01 on line ends and one reply grader; fixed in 0.1.1 after an A/B (D-32); the step 7 round on 0.1.1 is next. Steps 8 and 9 not started |
| Reference | The rebuilt answer key in the development workspace (`tools/workspace/workspace.sh hr-signal find-attrition-signals`, `rebuild-1/answer_key.py`, `rebuild-1/final.py`) |

Each step ends with a check that a script can run. A step starts only when the check of the step before passes.

| Step | Work | Check (pass line) |
|---|---|---|
| 1 | Plugin skeleton: `plugin.json` (0.1.0), `README.md`, the two skill folders, a copy of the fixture under `evals/fixtures/synthetic/` | `claude plugin validate` passes; no `../` path in the plugin; nothing generated inside it |
| 2 | `preprocess.py schema` and `apply`: identifier withholding, column mapping check, reference-date cut, D-22 pseudonyms, the tables of design section 3. People hired after the reference date are dropped (the negative tenure in the draft) | Unit tests: two runs give byte-identical tables; no identifier value in any table or printed line; a renamed column is accepted through the mapping, a missing scoring column is recorded (D-09), a mapping to a missing column exits 2 |
| 3 | `verify.py`: the rules of design section 4 ported from `answer_key.py`, the summary, the report and identifier checks | Golden test on the fixture: the figures of design section 8, last column (상 10 / 중 88 / 하 79, lift 2.08, 33/44, 84/165 plus 6, labels 14 and 41). A unit test parses `references/indicators.md` and fails if a threshold differs from the code |
| 4 | `references/indicators.md`, `input-schema.md`, `report-template.md` | The parse test of step 3; every field of the table schema appears in `input-schema.md` |
| 5 | `find-attrition-signals/SKILL.md`: the four stages, judgment per step, the rules on identifiers and protected columns | Under 500 lines (C-08). Eval case `fixture-run`: graders on the reply and the report numbers; `verify.py` exit 0 at the end (C-02) |
| 6 | `make_dashboard.py` and `make-signal-dashboard/SKILL.md` | Unit tests: the shared page has no pseudonym; counts equal `calc.csv`; refuses when `verify.txt` has differences (C-09). Eval case `dashboard-run` |
| 7 | Eval cases for C-01, C-05, C-06: the same input twice, no exit records, few leavers, cap reached, a renamed column, a missing scoring column, a missing optional column | Each case passes twice on Haiku; `calc.csv` of the two runs of `fixture-run` is byte-identical and equal to the answer key (C-01) |
| 8 | Model check: the eval suite on Sonnet and Opus, 3 runs each | Every run passes the graders and `verify.py` reports no difference; no name or employee number in any output or trace (C-07) |
| 9 | Snapshot with `tools/skill-ab` as the A/B baseline for later changes; install in the profile | Snapshot listed under `../.workspace/hr-signal/_snapshots/`; the installed plugin's version matches `plugin.json` |

Order of risk: steps 2 and 3 carry the arithmetic, so they come before any instruction text. Step 5 is where the
model's computation can drift; `verify.py` is what catches it, so step 3 must pass first.

Not in this plan: behavior indicators (D-11), and checking the thresholds on data other than the one fixture.
