#!/usr/bin/env bash
# Copies the analysis result of the synthetic fixture (with its 요약 sheet) into the run's working folder.
# Path: case folder -> skill folder -> evals -> plugin root.
set -eu
cp "$(dirname "$0")/../../../fixtures/dashboard/T4.xlsx" ./퇴직위험결과_202604.xlsx
