#!/usr/bin/env bash
# Builds this case's inputs in the run's working folder from the committed synthetic
# HR workbook. Path: case folder -> evals/make_dashboard -> evals -> plugin root.
set -eu
helper="$(dirname "$0")/../../../skills/make_dashboard/tests/build_inputs.py"
python3 -B "$helper" --to . --no-hr
mv ./퇴직위험결과_202604.xlsx ./퇴직위험_결과_202604.xlsx
