#!/usr/bin/env bash
# Builds a verified run folder hr_out/2026-04-30 from the plugin's synthetic workbook with the plugin's own scripts,
# standing in for a finished find-attrition-signals run.
# Path: case folder -> evals/make-signal-dashboard -> evals -> plugin root.
set -eu
P="$(cd "$(dirname "$0")/../../.." && pwd)"
S="$P/skills/find-attrition-signals/scripts"
cp "$P/evals/fixtures/synthetic/hr_fixture_2026-04-30.xlsx" ./인사데이터_2026-04-30.xlsx
python3 -B "$S/preprocess.py" apply --input ./인사데이터_2026-04-30.xlsx --mapping "$P/tests/fixture_mapping.json" --out hr_out >/dev/null
python3 -B - "$S" hr_out/2026-04-30 <<'EOF'
import csv, sys
sys.path.insert(0, sys.argv[1])
import verify
from pathlib import Path
run = Path(sys.argv[2])
calc, _, _ = verify.compute(*verify.load_run(run))
with open(run / "calc.csv", "w", encoding="utf-8", newline="") as f:
    w = csv.DictWriter(f, fieldnames=verify.CALC_HEADER, lineterminator="\n")
    w.writeheader()
    w.writerows(calc)
EOF
python3 -B "$S/verify.py" --run hr_out/2026-04-30 >/dev/null
