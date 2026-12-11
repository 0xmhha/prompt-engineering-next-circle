#!/usr/bin/env bash
# Copies the handbook's T3 result workbook into the run's working folder.
# Path: case folder -> skill folder -> evals -> plugin root.
set -eu
cp "$(dirname "$0")/../../../fixtures/dashboard/T3.xlsx" ./퇴직위험결과_202604.xlsx
