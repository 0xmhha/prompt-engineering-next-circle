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

## Run

```
python3 reference.py ../../assets/hr-plugin/hr_fixture_2026-04-30.xlsx
python3 -m unittest test_reference test_compare
```

Output goes to `../.workspace/hr-plugin/hr-risk/reference/`, outside the
repository:

- `reference.json`: per-employee values keyed by 순번ID, organizations,
  company values. No names or employee IDs.
- `private/대응표.csv`: 순번ID to employee ID, file mode 0600.

The script prints only aggregates. Use synthetic fixtures only.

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
- Summary format criterion A: block order, three numbered lines, the fixed
  score sentence, no names or employee IDs, and every number found in the
  result workbook. The grade table and the HR action lines are also compared
  with the answer key.
- The mapping file: location and agreement with the answer key's mapping.

`set` applies the pass lines of decision 11 and counts each value in the four
cells of decision 8. Reports name no person: values are keyed by 순번ID,
organization or axis, and leak checks give counts only.
