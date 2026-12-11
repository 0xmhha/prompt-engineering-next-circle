# hr-skill-lite

The two HR skills of `hr-plugin`, written as instructions only. The plugin ships no scripts: when a skill runs,
the model reads `SKILL.md` and writes the code it needs. It exists to practise writing a short skill and to test
which sentences change the result.

| Skill | Does |
|---|---|
| `analyze-hr-attrition-risk` | Grades attrition risk (상/중/하) from an HR workbook; writes `퇴직위험결과_YYYYMM.xlsx`, `private/id_map.csv` and a 3-line reply |
| `make_dashboard` | Turns the result workbook into `dashboard_share.html`, a static page with counts per grade and per team |

## Use synthetic data only

The model opens the workbook itself, so the names and employee IDs in it enter the conversation and are sent to
the model. In 14 of 16 analysis runs checked on 2026-12-11, synthetic names and IDs appeared in the agent's tool
output. Nothing in this plugin checks the result files for identifiers; the rule in `SKILL.md` is the only guard.
For real HR data use `hr-plugin`, where local scripts read the workbook and check the result files.

## Evals

| Case | Input | Expected |
|---|---|---|
| `analyze-hr-attrition-risk/fixture-run` | `fixtures/synthetic/hr_fixture_2026-04-30.xlsx` | 상 10 / 중 41 / 하 135, leaver rates 11.8% and 50.0%, 12 leavers graded 하, 5 stayers graded 상 |
| `make_dashboard/t1` | `fixtures/dashboard/T1.xlsx` (상 2, 중 1, 하 1) | 전체 인원 4, 미분류 0, 고위험 비율 50.0% |
| `make_dashboard/t2` | `fixtures/dashboard/T2.xlsx` (T1 and 2 blank grades) | 6, 2, 33.3% |
| `make_dashboard/t3` | `fixtures/dashboard/T3.xlsx` (3 blank grades) | 3, 3, 0.0% |

All graders are deterministic (`file_exists`, `regex`). A result workbook is a zip file, so the analysis graders
read the final reply; check the workbook itself with a script on the kept run files.

```bash
python3 tools/skill-ab/skill_ab.py run --plugin plugins/hr-skill-lite --skill make_dashboard --a <snapshot> --runs 3
```

## Documents

- `PLAN.md`: the six steps, the indicators with their numbers on the synthetic fixture, expected values, rules.
- `docs/specs/hr-skill-lite/00-decisions.md` in the repository: decisions.
- `docs/specs/hr-skill-lite/01-sentence-experiments.md`: which sentences were tested, and how.

Install one of `hr-plugin` and `hr-skill-lite` at a time when testing by hand: both have skills with the same names.
