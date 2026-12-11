#!/usr/bin/env bash
# Copies the plugin's synthetic workbook into the run's working folder.
# Path: case folder -> skill folder -> evals -> plugin root.
set -eu
cp "$(dirname "$0")/../../../fixtures/synthetic/hr_fixture_2026-04-30.xlsx" ./인사데이터_2026-04-30.xlsx
