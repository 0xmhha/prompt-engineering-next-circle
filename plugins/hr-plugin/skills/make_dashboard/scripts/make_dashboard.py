"""Build the HR attrition risk dashboards from an analyze-hr-attrition-risk result workbook.

Usage:
    python3 make_dashboard.py build --result <result workbook> [--input <HR workbook>]
        [--id-map <id_map.csv>] [--out <folder>] [--overwrite]

Writes dashboard_<date>.html and dashboard_share_<date>.html (plus _v<version> while the plugin is 0.x,
and the run folder's -r<N> for a repeated run). Both open offline in a browser.
The script never prints a name, an employee number, or an input value.
"""

import argparse
import json
import sys
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

# Set before the sibling imports below: building a dashboard must not write scripts/__pycache__/
# inside the plugin, which an install or update would copy into the plugin cache (analyze-hr-attrition-risk D-28).
sys.dont_write_bytecode = True

from errors import DashboardError, ExitCode, InputRejected, PrivacyCheckFailed  # noqa: E402
from render import Variant, build_payload, render_html, write_html  # noqa: E402
from share_check import scan_html  # noqa: E402
from sources import (  # noqa: E402
    Identifiers,
    Identity,
    ResultData,
    check_same_reference,
    default_id_map,
    load_identifiers,
    load_identity,
    load_result,
)

DASHBOARD_PREFIX: Final = "dashboard"
SHARE_PREFIX: Final = "dashboard_share"
_DEV_MAJOR: Final = "0"
PLUGIN_MANIFEST: Final = Path(".claude-plugin") / "plugin.json"

NOTE_NO_INPUT: Final = (
    "원본 인사데이터를 주지 않아 가명ID로만 표시합니다. "
    "이름과 사번을 보려면 같은 달 원본 엑셀을 함께 넣어 다시 만드세요."
)
NOTE_NO_ID_MAP: Final = (
    "가명 대응표(id_map.csv)를 찾지 못해 이름과 사번을 붙이지 못했습니다. "
    "analyze-hr-attrition-risk 실행 폴더의 private/id_map.csv를 함께 주세요."
)
NOTE_NO_NAME_COLUMN: Final = "원본에 이름 열이 없어 사번만 표시합니다."

SECTION_LABELS: Final = {
    "indicators": "직원별 지표",
    "info": "분석 정보(기준일, 전사 평균)",
    "limits": "분석의 한계",
    "heatmap": "부서별 히트맵",
    "trend": "월간 추이",
    "backtest": "검증 결과",
    "quality": "데이터 품질",
    "hypotheses": "적용된 가설",
}


@dataclass(frozen=True, slots=True)
class Plan:
    """Which version to build for HR, with what identities, and where each file goes."""

    variant: Variant
    identities: dict[str, Identity]
    identifiers: Identifiers | None
    identity_note: str | None
    dashboard_path: Path
    share_path: Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="make_dashboard.py", description="HR attrition risk dashboards from an analyze-hr-attrition-risk result.")
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="write the HR dashboard and the share dashboard")
    build.add_argument("--result", type=Path, required=True, help="the analyze-hr-attrition-risk result workbook (.xlsx)")
    build.add_argument("--input", type=Path, help="the same month's HR workbook, for names and employee numbers")
    build.add_argument("--id-map", type=Path, help="private/id_map.csv of the same run")
    build.add_argument("--out", type=Path, help="folder for the share file (default: the result workbook's folder)")
    build.add_argument("--overwrite", action="store_true", help="replace dashboards that already exist")
    return parser


def plugin_version(start: Path) -> str | None:
    """Return the version in the nearest plugin.json at or above start, or None outside a plugin."""
    for candidate in (start.resolve(), *start.resolve().parents):
        manifest = candidate / PLUGIN_MANIFEST
        if manifest.is_file():
            version = json.loads(manifest.read_text(encoding="utf-8")).get("version")
            return str(version) if version else None
    return None


def file_name(prefix: str, reference_date: str | None, version: str | None, run_suffix: str = "") -> str:
    """Return <prefix>_<reference date>[_v<version>][-r<N>].html.

    The version is added only while the plugin is in development (0.x), so the
    dashboards of successive versions sit side by side for comparison. run_suffix
    is the -r<N> of a repeated run's folder, so the dashboards carry the same stem
    as the result files beside them (analyze-hr-attrition-risk D-27).
    """
    parts = [prefix]
    if reference_date:
        parts.append(reference_date)
    if version is not None and version.split(".", 1)[0] == _DEV_MAJOR:
        parts.append(f"v{version}")
    return "_".join(parts) + run_suffix + ".html"


def _installed_version() -> str | None:
    return plugin_version(Path(__file__).parent)


def _plan(args: argparse.Namespace, data: ResultData, version: str | None) -> Plan:
    out = (args.out or args.result.parent).resolve()
    dashboard_name = file_name(DASHBOARD_PREFIX, data.reference_date, version, data.run_suffix)
    share_path = out / file_name(SHARE_PREFIX, data.reference_date, version, data.run_suffix)
    if args.input is None:
        return Plan(Variant.PSEUDONYMOUS, {}, None, NOTE_NO_INPUT, out / dashboard_name, share_path)
    if not args.input.is_file():
        raise InputRejected(f"HR workbook '{args.input.name}' not found.")
    # Names from another month would sit beside this month's grades: stop before anything is joined.
    check_same_reference(data.reference_date, args.input)
    id_map = args.id_map or default_id_map(args.result)
    if id_map is None or not id_map.is_file():
        return Plan(Variant.PSEUDONYMOUS, {}, load_identifiers(args.input), NOTE_NO_ID_MAP, out / dashboard_name, share_path)
    pseudonyms = [str(e["pid"]) for e in data.employees]
    identities, identifiers, has_names = load_identity(args.input, id_map, pseudonyms)
    note = None if has_names else NOTE_NO_NAME_COLUMN
    # The named file lives beside the pseudonym map, in the folder only HR opens.
    return Plan(Variant.NAMED, identities, identifiers, note, id_map.resolve().parent / dashboard_name, share_path)


def ensure_outside_plugin(folder: Path) -> None:
    """Stop if the folder is inside a Claude Code plugin.

    Raises:
        InputRejected: the folder is the plugin folder or lies inside one.
    """
    resolved = folder.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / PLUGIN_MANIFEST).is_file():
            raise InputRejected(
                f"Output folder '{resolved}' is inside the plugin folder '{candidate}'. "
                "Installing the plugin copies that folder, results included, into the plugin cache. "
                "Run from the repository root, or pass an output folder outside the plugin."
            )


def _check_free(paths: Sequence[Path], overwrite: bool) -> None:
    existing = [p.name for p in paths if p.exists()]
    if existing and not overwrite:
        raise InputRejected(f"{', '.join(existing)} already exists. Rerun with --overwrite to replace it.")


def build(args: argparse.Namespace, version: str | None) -> int:
    """Render both versions, scan them, and write them only if every scan passes."""
    if not args.result.is_file():
        raise InputRejected(f"Result workbook '{args.result.name}' not found.")
    data = load_result(args.result)
    plan = _plan(args, data, version)
    for folder in (plan.dashboard_path.parent, plan.share_path.parent):
        ensure_outside_plugin(folder)
    _check_free([plan.dashboard_path, plan.share_path], args.overwrite)

    dashboard = render_html(build_payload(data, plan.variant, plan.identities, plan.identity_note))
    share = render_html(build_payload(data, Variant.SHARE, {}, None))
    problems = [
        *scan_html(
            plan.dashboard_path.name, dashboard, plan.identifiers,
            allow_identifiers=plan.variant is Variant.NAMED, allow_pseudonyms=True,
        ),
        *scan_html(plan.share_path.name, share, plan.identifiers, allow_identifiers=False, allow_pseudonyms=False),
    ]  # fmt: skip
    if problems:
        found = "; ".join(f"{p.kind} in {p.file}" for p in problems)
        raise PrivacyCheckFailed(f"Privacy check failed, nothing written: {found}. This is a bug in the skill.")

    plan.share_path.parent.mkdir(parents=True, exist_ok=True)
    write_html(plan.dashboard_path, dashboard, private=plan.variant is Variant.NAMED)
    write_html(plan.share_path, share, private=False)

    print(f"Dashboard ({plan.variant.value}): {plan.dashboard_path}")
    print(f"Share: {plan.share_path}")
    if plan.identity_note:
        print(f"Note: {plan.identity_note}")
    for section, reason in data.unavailable.items():
        print(f"Not shown: {SECTION_LABELS.get(section, section)}: {reason}")
    return ExitCode.OK


def main(argv: Sequence[str] | None = None, *, version: Callable[[], str | None] = _installed_version) -> int:
    """Run the command line. Returns the exit code. The plugin version is injectable for tests."""
    args = _parser().parse_args(argv)
    try:
        return build(args, version())
    except DashboardError as err:
        print(str(err), file=sys.stderr)
        return err.exit_code
    except Exception as err:  # noqa: BLE001 - top-level boundary: report without input values, then exit
        frame = traceback.extract_tb(err.__traceback__)[-1]
        print(f"Unexpected error: {type(err).__name__} at {Path(frame.filename).name}:{frame.lineno}", file=sys.stderr)
        return ExitCode.UNEXPECTED


if __name__ == "__main__":
    sys.exit(main())
