# hr-plugin development

For changing the plugin. Using it: [README.md](README.md). What the skills must
do: [SPEC.md](SPEC.md). Why each rule exists: the linked section of
[DECISIONS.md](DECISIONS.md). Overview and remaining work, in Korean:
[PLAN.md](PLAN.md).

## Tests

```bash
python3 -B -m unittest discover -s tests -v
(cd skills/make_dashboard && python3 -B -m unittest discover -s tests -v)
```

- The dashboard filter test needs Node; without it that test is skipped.
- `-B` keeps the test run from writing `__pycache__/` inside the plugin; the skill
  scripts turn bytecode off themselves ([no bytecode](DECISIONS.md#no-bytecode-in-the-plugin)).
- Test data is synthetic: `evals/fixtures/synthetic/` holds a generated workbook
  for a fictional company. The script tests and the eval cases both use it ([eval inputs](DECISIONS.md#eval-cases-and-inputs)).

## Run names

- The run folder and every dated file carry the reference date ([run names](DECISIONS.md#run-names)).
- While the version is 0.x they also carry `_v<version>`, and a rerun of an
  existing stem writes `<stem>-r<N>/` instead of stopping. `--overwrite`
  replaces `<stem>/` itself. From 1.0.0 both suffixes go.

## Where development output goes

- Run both skills from the repository root with `--out ../.workspace/hr-plugin/<skill>`
  ([output locations](DECISIONS.md#output-locations)). Without `--out`, analyze writes to `out/analyze-hr-attrition-risk/` under the
  current folder and make-dashboard writes beside the result workbook.
- Eval workspaces go in `../.workspace/hr-plugin/<skill>/`, relative to the
  repository root. `tools/workspace/workspace.sh hr-plugin <skill>` prints and
  creates that folder.
- Both scripts exit 2 when an output folder is inside a plugin folder.

## Evals

- Cases: `evals/analyze-hr-attrition-risk/` (7) and `evals/make_dashboard/` (4), at
  the plugin root because `claude plugin eval` refuses eval folders inside `skills/`
  ([eval cases](DECISIONS.md#eval-cases-and-inputs)).
- Inputs: each case's `place-files.sh` builds the files named on its prompt's
  `Input files:` line with `evals/eval_inputs.py`. No input copies are kept.
- Running: `claude plugin eval` runs `place-files.sh` only with `--scaffold`. Always
  pass `--output-dir` outside the plugin; the default is `evals/results/` inside it.
- Graders: file contents are judged from the file; rules about what the
  agent must not open or change are `tool_used` graders with `max: 0` ([eval graders](DECISIONS.md#eval-graders)).
  `tests/test_eval_graders.py` checks both.
- Results: [`evals/analyze-hr-attrition-risk/RESULTS.md`](evals/analyze-hr-attrition-risk/RESULTS.md)
  records runs from before the skill's current name and graders. No results
  are recorded for the current graders yet.

## Bumping the version

Grader file paths name the current version, and `tests/test_eval_graders.py` fails
until they match `.claude-plugin/plugin.json` ([eval graders](DECISIONS.md#eval-graders)). After changing the version,
from the plugin folder:

```bash
OLD=0.3.15 NEW=0.3.16
grep -rlF "_v$OLD" evals | xargs perl -pi -e "s/_v\Q$OLD\E(?![0-9])/_v$NEW/g"
```

Then install it into the profile:

```bash
claude plugin marketplace update hr-plugin-local
claude plugin update hr-plugin@hr-plugin-local
```

## Comparing versions

`tools/skill-ab` is planned but not in this repository yet. As described, it runs a
snapshot of the plugin and the edited plugin on the same cases, compares the
scripts' output on the synthetic workbook and the eval results, and writes a
verdict and a blind comparison page under `../.workspace/hr-plugin/<skill>/ab/`.
