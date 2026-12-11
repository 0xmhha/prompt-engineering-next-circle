#!/usr/bin/env python3
"""Monthly resignation-risk analysis for HR.

Run, do not read:
    python3 hr_risk.py analyze --input <workbook.xlsx> [--reference-date YYYY-MM-DD] [--out <output root>]
        [--overwrite] [--allow-as-of-mismatch]
    python3 hr_risk.py check --run <run folder> --input <workbook.xlsx>

Exit codes: 0 done, 1 unexpected error, 2 input rejected, 3 guard tripped (data
after the reference date), 4 identifier in a script-written file, 5 summary file
failed the result check.
"""

import argparse
import random
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Final

# Set before the sibling imports below: running the skill must not write scripts/__pycache__/
# inside the plugin, which an install or update would copy into the plugin cache (D-28).
sys.dont_write_bytecode = True

import check  # noqa: E402
import output  # noqa: E402
from backtest import run_backtest  # noqa: E402
import reference_date  # noqa: E402
from dataset import load_dataset, read_as_of_dates  # noqa: E402
from errors import ExitCode, HrRiskError  # noqa: E402
from features import compute_features, distribution_report, monthly_overtime  # noqa: E402
from rules import Grade  # noqa: E402
from scoring import score_population  # noqa: E402

DEFAULT_OUT: Final = Path("out/analyze-hr-attrition-risk")


def _installed_version() -> str | None:
    return output.plugin_version(Path(__file__).parent)


def _local_today() -> date:
    return datetime.now().astimezone().date()


def _reference_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(f"reference date must be YYYY-MM-DD, got '{text}'") from err


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hr_risk.py", description="Monthly resignation-risk analysis for HR.")
    commands = parser.add_subparsers(dest="command", required=True)
    analyze = commands.add_parser("analyze", help="score the workbook and write the result files")
    analyze.add_argument("--input", type=Path, required=True, help="the HR workbook (.xlsx)")
    analyze.add_argument(
        "--reference-date", type=_reference_date,
        help="default: a date in the input file name, else the single as_of, else the last day of the previous month",
    )  # fmt: skip
    analyze.add_argument(
        "--allow-as-of-mismatch", action="store_true",
        help="run even when the reference date differs from as_of in v_employees_current",
    )  # fmt: skip
    analyze.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output root (default: {DEFAULT_OUT})")
    analyze.add_argument(
        "--overwrite", action="store_true",
        help="replace the run folder <stem>/; without it a development (0.x) rerun goes to <stem>-r<N>/",
    )  # fmt: skip
    check_command = commands.add_parser("check", help="check the result files before they are shared")
    check_command.add_argument("--run", type=Path, required=True, help="the run folder analyze printed")
    check_command.add_argument("--input", type=Path, required=True, help="the same HR workbook")
    return parser


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")


def _complain(text: str) -> None:
    sys.stderr.write(text + "\n")


def _analyze(
    args: argparse.Namespace, today: Callable[[], date], rng: random.Random, version: str | None
) -> ExitCode:
    output.ensure_outside_plugin(args.out)
    as_of = read_as_of_dates(args.input)
    choice = reference_date.resolve(args.reference_date, args.input.name, as_of, today())
    reference_date.ensure_matches_as_of(choice, as_of, allowed=args.allow_as_of_mismatch)
    reference = choice.value
    # Said before any check that can stop the run, so the user always learns the date and its source.
    _say(f"Reference date: {reference.isoformat()} (from {choice.source})")
    names = output.choose_run_names(args.out, output.RunNames(reference, output.version_tag(version)), args.overwrite)
    run_folder = output.run_folder_for(args.out, names)
    output.ensure_outside_plugin(run_folder)
    if names.repeat > 1:
        _say(f"Earlier runs of this version are kept; this run is {names.stem}.")

    dataset, quality = load_dataset(args.input, reference)
    features = compute_features(dataset)
    scoring = score_population(dataset, features)
    distribution = distribution_report(features, scoring.caught)
    pseudonyms = output.assign_pseudonyms([e.employee_id for e in dataset.employees], rng)
    ties = output.tie_keys(scoring.employees, features, dataset.reference_date)
    backtest = run_backtest(scoring, dataset.labels, pseudonyms) if dataset.labels is not None else None
    analysis = output.build_analysis(dataset, quality, distribution, scoring, backtest, pseudonyms, ties, names)
    trend = monthly_overtime(dataset, {e.employee_id: (e.unit, e.division) for e in scoring.employees})
    output.write_run(
        run_folder,
        output.RunResults(
            quality, distribution, scoring, backtest, pseudonyms, analysis, features, trend, dataset.reference_date,
            names, ties,
        ),
    )

    identifiers = check.load_identifiers(args.input)
    leaks = check.scan_files(run_folder / output.RESULT_DIR, identifiers, only=(names.analysis, names.workbook))
    _say(f"Run folder: {run_folder}")
    if leaks:
        for problem in leaks:
            _complain(problem.message)
        _complain("An identifier reached a result file. This is a bug: do not use these results.")
        return ExitCode.IDENTIFIER_IN_SCRIPT_OUTPUT
    counts = scoring.counts_after_cap
    backtest_note = "backtest ran" if backtest is not None else "backtest skipped: no 퇴사라벨 sheet"
    _say(
        f"Done: {len(dataset.employees)} employees, "
        f"상 {counts[Grade.HIGH]} / 중 {counts[Grade.MEDIUM]} / 하 {counts[Grade.LOW]}; {backtest_note}. "
        f"Next: read {output.RESULT_DIR}/{names.analysis}."
    )
    return ExitCode.OK


def _check(args: argparse.Namespace) -> ExitCode:
    problems = check.run_check(args.run, args.input)
    _say(f"Run folder: {args.run}")
    for problem in problems:
        _complain(problem.message)
    code = check.exit_code_for(problems)
    if code is ExitCode.OK:
        _say("Check passed: no identifiers, every number found in the analysis file, format complete.")
    elif code is ExitCode.SUMMARY_FAILED_CHECK:
        _complain("Fix the summary file as each message says, then run check again.")
    else:
        _complain("A script-written file holds an identifier. This is a bug: do not use these results.")
    return code


def main(
    argv: Sequence[str] | None = None,
    *,
    today: Callable[[], date] = _local_today,
    rng: random.Random | None = None,
    version: Callable[[], str | None] = _installed_version,
) -> int:
    """Run one command and return its exit code.

    The clock, random source, and plugin version are injectable for tests.
    """
    args = _parser().parse_args(argv)
    try:
        if args.command == "analyze":
            return int(_analyze(args, today, rng or random.SystemRandom(), version()))
        return int(_check(args))
    except HrRiskError as err:
        _complain(str(err))
        return int(err.exit_code)
    except Exception as err:  # noqa: BLE001 - top-level boundary; the message may hold input values, so it is not printed
        frame = traceback.extract_tb(err.__traceback__)[-1]
        _complain(
            f"Unexpected error {type(err).__name__} at {Path(frame.filename).name}:{frame.lineno}. "
            "This is a bug in the analyze-hr-attrition-risk skill."
        )
        return int(ExitCode.UNEXPECTED)


if __name__ == "__main__":
    sys.exit(main())
