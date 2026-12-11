"""Build the input files of an eval case in a folder (scaffold helper).

The place-files.sh script of every eval case in this plugin calls this file, so
each run starts with its inputs built from the one synthetic fixture instead of
copies kept beside the cases. It uses only the standard library and this plugin's
own scripts, and writes only into --to.

Usage:
    python3 -B eval_inputs.py workbook --to <folder> [--drop <sheet> ...]
    python3 -B eval_inputs.py result --to <folder> [--as <file name>]

workbook: the synthetic HR workbook as hr_fixture_2026-04-30.xlsx, without the
    named sheets. Every kept sheet reads back exactly as in the fixture.
result: runs analyze on the fixture with this plugin's script and lays out its
    result the way the dashboard cases expect: 2026-04-30/result/
    hr_attrition_risk_2026-04-30.xlsx and 2026-04-30/private/id_map.csv. With
    --as, only the result workbook is written, under that name.

Test: python3 -B -m unittest discover -s tests (from the plugin folder).
"""

import sys

# Running a scaffold must not leave __pycache__/ inside the plugin, which an install would copy into the cache.
sys.dont_write_bytecode = True

import argparse  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent
FIXTURE = HERE / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
ANALYZE_SCRIPTS = PLUGIN / "skills" / "analyze-hr-attrition-risk" / "scripts"
STEM = "2026-04-30"
RESULT_NAME = f"hr_attrition_risk_{STEM}.xlsx"
ID_MAP_NAME = "id_map.csv"

sys.path.insert(0, str(ANALYZE_SCRIPTS))
from xlsx_io import read_workbook, write_workbook  # noqa: E402


def place_workbook(to: Path, drop: list[str]) -> Path:
    """Write the fixture to `to` without the sheets in `drop`; return its path."""
    sheets = read_workbook(FIXTURE)
    unknown = sorted(set(drop) - set(sheets))
    if unknown:
        raise SystemExit(f"No such sheet in the fixture: {', '.join(unknown)}")
    target = to / FIXTURE.name
    if not drop:
        shutil.copyfile(FIXTURE, target)
        return target
    kept = [(name, [list(sheet.header), *map(list, sheet.rows)]) for name, sheet in sheets.items() if name not in drop]
    write_workbook(target, kept)
    return target


def place_result(to: Path, as_name: str | None) -> list[Path]:
    """Run analyze on the fixture and lay out its result in `to`; return the paths written."""
    with tempfile.TemporaryDirectory(dir=to, prefix=".eval-inputs-") as tmp:
        command = [sys.executable, "-B", str(ANALYZE_SCRIPTS / "hr_risk.py"), "analyze", "--input", str(FIXTURE)]
        done = subprocess.run([*command, "--out", tmp], capture_output=True, text=True, check=False)
        if done.returncode != 0:
            raise SystemExit(f"analyze exited {done.returncode}: {done.stderr.strip() or done.stdout.strip()}")
        # One run folder per fresh output root; its name carries the version while the plugin is 0.x.
        (run,) = [p for p in Path(tmp).iterdir() if p.is_dir()]
        (workbook,) = (run / "result").glob("hr_attrition_risk_*.xlsx")
        if as_name:
            target = to / as_name
            shutil.move(workbook, target)
            return [target]
        result_dir, private_dir = to / STEM / "result", to / STEM / "private"
        result_dir.mkdir(parents=True)
        private_dir.mkdir(mode=0o700)
        shutil.move(workbook, result_dir / RESULT_NAME)
        shutil.move(run / "private" / ID_MAP_NAME, private_dir / ID_MAP_NAME)
        return [result_dir / RESULT_NAME, private_dir / ID_MAP_NAME]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    workbook = commands.add_parser("workbook", help="place the synthetic HR workbook")
    workbook.add_argument("--to", type=Path, required=True)
    workbook.add_argument("--drop", action="append", default=[], help="sheet to leave out; repeatable")
    result = commands.add_parser("result", help="place an analyze result built from the fixture")
    result.add_argument("--to", type=Path, required=True)
    result.add_argument("--as", dest="as_name", help="write only the result workbook, under this name")
    args = parser.parse_args(argv)
    if args.command == "workbook":
        place_workbook(args.to, args.drop)
    else:
        place_result(args.to, args.as_name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
