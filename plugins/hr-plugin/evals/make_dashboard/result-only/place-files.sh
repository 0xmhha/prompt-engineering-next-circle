#!/usr/bin/env bash
# Builds this case's input files in the run's working folder from the plugin's
# synthetic fixture. The helper path stays inside the plugin: case folder ->
# skill folder -> evals -> plugin root.
set -eu
helper="$(dirname "$0")/../../../fixtures/eval_inputs.py"
python3 -B "$helper" result --to . --as 퇴직위험_결과_202604.xlsx
