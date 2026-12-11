#!/usr/bin/env bash
# Builds this case's input files in the run's working folder from the synthetic
# fixture. Case folder -> skill folder -> evals/, which holds the helper.
set -eu
helper="$(dirname "$0")/../../eval_inputs.py"
python3 -B "$helper" result --to . --as 퇴직위험_결과_202604.xlsx
