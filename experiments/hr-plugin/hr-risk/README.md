# hr-risk consistency experiment

The hr-risk skill computes its scores with the model. This folder holds the
answer key that model runs are checked against. It is not part of the plugin and
is never shipped.

## Why an answer key

Comparing runs with each other shows when the model is unstable. It cannot show
when every run agrees on the same wrong value. An earlier run reported one raise
rate for all 186 employees, while the data holds 65 different values. The answer
key catches that kind of error.

Each value in a run lands in one of four cells: stable or unstable across runs,
and matching or not matching the answer key.

## Files

| File | Purpose |
|---|---|
| `reference.py` | Computes the answer key. Its module docstring is the specification the skill text must match |
| `test_reference.py` | Unit tests for the rules (percentile, rounding, tie-breaks, windows) |
| `compare.py` | Checks model runs against the answer key and against each other |
| `test_compare.py` | Unit tests, plus end-to-end tests that build a perfect run and break it |
| `test_check_input.py` | Tests for the skill's input check (`references/check_input.py`) on an invented four-person workbook with one fault at a time |
| `run.py` | Runs the skill headless N times in isolated folders, with a cost cap |
| `test_run.py` | Unit tests for the runner's command, isolation and transcript parsing |

## Run

```
python3 reference.py ../../../assets/hr-plugin/hr_fixture_2026-04-30.xlsx
python3 -m unittest test_reference test_compare test_run test_check_input
```

Output goes to `../.workspace/hr-plugin/hr-risk/reference/`, outside the
repository:

- `reference.json`: per-employee values keyed by 순번ID, organizations,
  company values. No names or employee IDs.
- `private/대응표.csv`: 순번ID to employee ID, file mode 0600.

The script prints only aggregates. Use synthetic fixtures only.

`reference.json` records the SHA-256 of the `reference.py` that wrote it
(`생성기_해시`). `compare.py` refuses a key whose hash differs from the current
`reference.py` and prints the command to rebuild it, so a key built before the
rules changed cannot be compared against silently. The end-to-end tests in
`test_compare.py` build their own key from the fixture in a temporary folder
and do not read the one above.

## Running the skill

`run.py` starts the skill with its slash command, `/hr-plugin:hr-risk <path>`,
the way the plugin README tells users to. A request in plain words made the
model try to print the first rows of every sheet, names included, before it
loaded the skill (10 of 10 isolated runs), and changing the skill's description
did not help. The direct call showed no name or employee ID in 3 of 3 runs.
On 2026-12-19, after the sentence telling the skill to wait for a file path was
removed from its description, 4 of 4 plain requests that gave a path loaded the
skill before opening the workbook (claude-opus-5-5 only).
Record IDs such as `review_id` contain the employee ID; one earlier run printed
their range after it had loaded the skill, so the check covers the whole run.
This sends the synthetic fixture to the model API and costs money: about $0.73
a run with claude-opus-5-5.

```
python3 run.py --set <name> --model claude-opus-5-5 --runs 5 --parallel 5
```

## Checking runs

A run directory is the folder one `claude -p` run executed in. The checker
expects:

```
<run>/out/hr-plugin/hr-risk/퇴직위험_결과_YYYYMM.xlsx
<run>/out/hr-plugin/hr-risk-private/대응표_YYYYMM.csv
<run>/summary.md        the run's final chat message
```

```
python3 compare.py run <run-dir>    # writes <run-dir>/check.json
python3 compare.py set <set-dir>    # checks every run dir, writes set_report.json and set_report.md
```

What it checks, per run:

- Sheet and column names against the schema, row order, blank cells.
- Every value against the answer key, by value kind. Scores may differ by 0.5;
  values written with one decimal by 0.05; labels must match exactly.
- Grades: agreement with the answer key and overlap of the 상 group.
- Summary format criterion A: block order, nothing before the title line or
  after the three `확인할 점` lines, three numbered lines, the fixed
  score sentence, no names or employee IDs, and every number found in the
  result workbook. The grade table and the HR action lines are also compared
  with the answer key.
- Whether the run tried to read the workbook before the skill was loaded, and
  how many names and employee IDs tool results showed to the model. Both are
  reported, not part of criterion A.
- Whether work files stayed in the run's own folder under
  `out/hr-plugin/hr-risk-private/work/`, also reported only. It reads paths in
  tool inputs, so a path built at run time can escape it.
- The mapping file: location and agreement with the answer key's mapping.

`set` applies the pass lines of decision 11 and counts each value in the four
cells of decision 8. Reports name no person: values are keyed by 순번ID,
organization or axis, and leak checks give counts only.
