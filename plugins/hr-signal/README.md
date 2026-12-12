# hr-signal

Status: under construction (0.1.0). Scripts, references, skills and unit tests are done; the model evals have not
been run yet. Do not install it for real use yet.

Two skills for HR staff who check, once a month, which employees may leave voluntarily within 180 days:

| Skill | What it does |
|---|---|
| `find-attrition-signals` | A script pseudonymizes the HR workbook. The model computes indicators and grades (상/중/하) from `references/indicators.md`, and `scripts/verify.py` recomputes every value until they agree. The report is in Korean |
| `make-signal-dashboard` | A script turns the verified result into two offline HTML pages: one for HR with person rows by pseudonym, and one with team counts that may be shared |

Data: use synthetic data only while the plugin is under construction. The fixture is
`evals/fixtures/synthetic/hr_fixture_2026-04-30.xlsx` (186 synthetic people).

Requirements: Claude Code and Python 3.11 or later; the scripts use the standard library only.

Privacy: the scripts run locally and make no network calls; the dashboards load nothing from the network. Only
`preprocess.py` reads the workbook. Names and employee numbers stay in `<run>/private/`, which the model is told
never to open. Outputs are refused inside this plugin folder.

Install from this folder (after 0.1.0 is finished):

```bash
claude plugin marketplace add <path to this folder>
claude plugin install hr-signal@hr-signal-local --scope user
```

Evals: `evals/find-attrition-signals/fixture-run/` and `evals/make-signal-dashboard/dashboard-run/`.

Tests, from this folder:

```bash
python3 -B -m unittest discover -s tests
```

Specification: `docs/specs/hr-signal/` in the repository.
