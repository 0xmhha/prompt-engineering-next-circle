# skill-ab: Plan

Status: agreed 2026-12-11. Steps 1 to 7 done on 2026-12-11, except step 7's blind tally, which waits for the
user's votes. Step 7's first experiment (B without the `check` step, on `monthly-run`) gave "A wins", but B
still ran `check` in every run; the `llm` graders had missed numbers in the middle of long traces. That led
to hr-plugin D-31 and D-32. The second experiment (B passes the file name's date as `--reference-date`, on
`no-date`, `2026-12-11_2ea9b5fa_vs_5b2e12ed`) gave A 3/3, B 0/3, "A wins", and the trace of every run
confirms the change in behaviour.
Each step ends with its check passing. Step 3's last check (an A/B list of 0.3.11 against a later version)
cannot be produced, because layer 1 stops when an arm fails its A/A check; instead, all 40 A/A differences
of 0.3.11 were confirmed to sit in tie-ordered places (`medium_risk_top`, employee sheet rows, the dashboard).

| Step | Work | Check |
|---|---|---|
| 1 | Make the 11 hr-plugin eval cases runnable: `place-files.sh` copies from the plugin's own `fixtures/` (inside the plugin, no `../` beyond it); the variants without a sheet are built by a scaffold script with the standard library. Find out which grader types `claude plugin eval` accepts besides `llm` | `claude plugin eval` with `--scaffold`, one run of `monthly-run` and one of `result-only`, Haiku: scaffold places the files and the run reaches the skill. Cost printed |
| 2 | `tools/skill-ab/` skeleton, `snapshot`, README (what it does, network use, how to test) | Unit tests for hashing and skips |
| 3 | Layer 1 and its A/A check, `targets/hr-plugin.json` | Unit tests; 0.3.11 snapshot fails A/A, 0.3.12 passes; A/B of 0.3.11 vs 0.3.12 lists only the tie order |
| 4 | Layer 2 runner, collection into `runs/`, verdict, index | Stub-`claude` tests; live smoke with A = B on one case |
| 5 | `blind.html` and `reveal` | Unit tests; open the page offline once by hand |
| 6 | Docs: `AGENTS.md` "Where things go" row for experiments; hr-plugin README "Comparing versions"; memory note | Read-through |
| 7 | First real experiment, chosen by the user (for example the handbook's one-sentence change) | Verdict and blind tally recorded in the index |

Cost before step 7: steps 1 and 4 make about four Haiku runs. Step 7 makes
cases × runs × 2 runs; on the earlier mean of about 129k tokens per hr-plugin run,
one case with three runs per arm is about 0.8M tokens.
