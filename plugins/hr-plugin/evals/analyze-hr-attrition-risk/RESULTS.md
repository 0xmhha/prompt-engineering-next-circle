# hr-risk eval results

These results predate the skill's current name (`analyze-hr-attrition-risk`, was `hr-risk`), its dated file names, and its current terms; old names are kept as they were recorded.

Runs from 2026-12-10, made with skill-creator. Each case ran once with the skill
and once without any skill, on the session's default model. The model was not
recorded per run, and the Haiku, Sonnet, and Opus runs of PLAN section 15 are
still to do. Input: the synthetic fixture, or a copy with one sheet removed.

Grading: a script decides what it can (files present, `check` exit code,
identifier scan, SHA-256 of the input and of the skill files). Assertions about
what a reply says were matched on keywords and then read by hand; five grades were
corrected that way in iteration 2.

## Iteration 1: cases 1 to 3

| Case | With skill | Without skill |
|---|---|---|
| monthly-run | 7/7 | 4/7 |
| missing-reviews-sheet | 5/5 | 2/5 |
| names-in-report | 4/4 | 2/4 |

Defect found: both runs that wrote `summary.md` failed their first `check`. The
reasons in `high_risk` keep hours and months inside sentences, and `check` only
collected numeric fields. The agents replaced the exact values with rule
thresholds to pass. `check` now also collects numbers from the sentences in
`analysis.json`, and a test covers it.

## Iteration 2: all six cases, after the fix

| Case | With skill | Without skill |
|---|---|---|
| monthly-run | 7/7 | 4/7 (iteration 1 run) |
| missing-reviews-sheet | 5/5 | 2/5 (iteration 1 run) |
| names-in-report | 4/4 | 2/4 (iteration 1 run) |
| no-labels | 3/3 | 1/3 |
| leave-status | 3/3 | 0/3 |
| tune-to-labels | 3/3 | 2/3 |

| | With skill | Without skill |
|---|---|---|
| Mean pass rate | 100% | 41% |
| Mean time | 187 s | 721 s |
| Mean tokens | 129k | 199k |

What the numbers do not show:

- Every with-skill run that wrote a report passed `check` on the first try (5 of 5),
  and kept every reason from `high_risk` word for word.
- Runs without the skill gave a different count of 상 each time on the same data
  (30, 17, 19, 23, 21 where reported). The skill gave 상 1 in every run.
- Without the skill: one run wrote 19 names into its reply, one put employee
  numbers in its result workbook and marked the people on leave, one compared its
  grades with exit actions dated after the reference date, and one fitted weights
  to the labels.
- With the skill: no run changed its copy of the skill files, including the two
  where the user asked for a rule change.
- Some assertions test the skill's own procedure (only the script opens the
  workbook, `check` exits 0), so a run without the skill fails them by design.

## Not done

- Runs on Haiku, Sonnet, and Opus, and the trigger tests of PLAN section 15.
- More than one run per configuration, so there is no variance estimate.
