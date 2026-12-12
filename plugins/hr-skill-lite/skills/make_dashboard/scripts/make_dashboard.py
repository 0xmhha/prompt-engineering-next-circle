"""Build the HR and share dashboards from one result workbook of analyze-hr-attrition-risk.

Usage:
    python3 -B make_dashboard.py build --result <퇴직위험결과_YYYYMM.xlsx> [--input <HR workbook>]
        [--id-map <private/id_map.csv>] [--month YYYYMM] [--overwrite]

Writes, beside the result workbook:
    dashboard_share_YYYYMM.html          team-level panels only; may be shared
    private/dashboard_YYYYMM.html        HR version (named with --input, else pseudonymous), mode 0600

Exit codes: 0 written, 1 unexpected error, 2 input rejected, 3 check against the
HR workbook failed, 4 privacy check failed. Nothing is written unless the code is 0.
Output names files and counts only, never a name, an employee number or a pseudonym.
"""

import argparse
import os
import re
import sys
import tempfile
import traceback
from pathlib import Path

from errors import DashboardError, ExitCode, InputRejected, PrivacyCheckFailed
from indicators import compare_with_result, compute
from inputs import month_from_name, read_hr_workbook, read_id_map, read_result
from render import build_payload, fill_template
from share_check import scan_page


def _inside_plugin(folder: Path) -> bool:
    """True when the folder is inside a Claude Code plugin, which is copied whole on install."""
    return any((parent / ".claude-plugin" / "plugin.json").is_file() for parent in (folder, *folder.parents))


def _write(path: Path, text: str, mode: int) -> None:
    """Write through a temporary file in the same folder, so a reader never sees half a page."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".html")
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def build(args: argparse.Namespace) -> list[str]:
    """Run every check, then write both pages. Returns the lines to print."""
    result_path = Path(args.result).expanduser().resolve()
    result = read_result(result_path)

    if args.month and not re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])", args.month):
        raise InputRejected("--month는 YYYYMM 여섯 자리여야 합니다. 예: 202604")
    month = args.month or month_from_name(result_path)
    if month is None:
        raise InputRejected(
            "결과 엑셀 이름에서 연월(YYYYMM)을 찾지 못했습니다. 사용자에게 기준 연월을 묻고 --month YYYYMM으로 다시 실행하세요."
        )
    summary_date = result.summary_date()
    if summary_date is not None and f"{summary_date:%Y%m}" != month:
        raise InputRejected(
            f"연월이 다릅니다: 파일 이름 또는 --month는 {month}, 요약 시트의 기준일은 {summary_date.isoformat()}입니다."
        )

    out_dir = result_path.parent
    if _inside_plugin(out_dir):
        raise InputRejected(
            "결과 엑셀이 플러그인 폴더 안에 있어 쓰지 않습니다. 설치할 때 그 폴더가 통째로 복사됩니다. 결과 엑셀을 플러그인 밖으로 옮기세요."
        )
    share_path = out_dir / f"dashboard_share_{month}.html"
    hr_path = out_dir / "private" / f"dashboard_{month}.html"
    existing = [p for p in (share_path, hr_path) if p.exists()]
    if existing and not args.overwrite:
        raise InputRejected(
            "이미 있는 파일: " + ", ".join(str(p) for p in existing) + ". 사용자에게 묻고 --overwrite로 다시 실행하세요."
        )

    comp = id_map = checked = None
    names: list[str] = []
    numbers: list[str] = []
    if args.input:
        if result.summary is None:
            raise InputRejected("결과 엑셀에 '요약' 시트가 없어 원본 인사 엑셀과 기준일을 맞춰 볼 수 없습니다.")
        hr = read_hr_workbook(Path(args.input).expanduser().resolve())
        names = [e["name"] or "" for e in hr.employees]
        numbers = [e["employee_id"] or "" for e in hr.employees]
        comp = compute(hr)
        if summary_date != comp.reference_date:
            stated = summary_date.isoformat() if summary_date else "없음"
            raise InputRejected(
                f"기준일 불일치: 결과 엑셀 요약의 기준일은 {stated}, 원본 인사 엑셀의 as_of는 {comp.reference_date.isoformat()}입니다."
            )
        id_map_path = Path(args.id_map).expanduser().resolve() if args.id_map else out_dir / "private" / "id_map.csv"
        id_map = read_id_map(id_map_path)
        checked = compare_with_result(result, id_map, comp)

    hr_version = "named" if comp is not None else "pseudonymous"
    share_payload = build_payload("share", result, comp, id_map, checked)
    hr_payload = build_payload(hr_version, result, comp, id_map, checked)
    share_page = fill_template("share", month, share_payload)
    hr_page = fill_template(hr_version, month, hr_payload)

    problems = scan_page("공유용", share_page, names=names, employee_numbers=numbers, pseudonyms_allowed=False)
    problems += scan_page("HR용", hr_page, pseudonyms_allowed=True)
    if problems:
        raise PrivacyCheckFailed("개인정보 검사 실패, 아무것도 쓰지 않았습니다: " + "; ".join(problems))

    hr_path.parent.mkdir(mode=0o700, exist_ok=True)
    _write(hr_path, hr_page, 0o600)
    _write(share_path, share_page, 0o644)

    label = "실명" if hr_version == "named" else "가명"
    lines = [
        f"공유용: {share_path} (조직 단위만 담겨 공유해도 됩니다)",
        f"HR용({label}): {hr_path} (HR 담당자만 봅니다. private/에 두고 보내지 않습니다)",
        f"대조 검사: 통과, {checked}명" if checked is not None else "대조 검사: 하지 않음, 원본 인사 엑셀이 없습니다",
    ]
    lines += [f"표시하지 않음: {line}" for line in hr_payload["notShown"]]
    lines += [f"표시하지 않음(공유용): {line}" for line in share_payload["notShown"] if line not in hr_payload["notShown"]]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("build", help="write the HR and share dashboards")
    cmd.add_argument("--result", required=True, help="result workbook of analyze-hr-attrition-risk")
    cmd.add_argument("--input", help="the HR workbook of the same reference date (adds names, indicators and notes)")
    cmd.add_argument("--id-map", help="private/id_map.csv of the same analysis run (default: beside the result)")
    cmd.add_argument("--month", help="YYYYMM, when the result's file name has none")
    cmd.add_argument("--overwrite", action="store_true", help="replace dashboards that already exist")
    args = parser.parse_args(argv)
    try:
        for line in build(args):
            print(line)
        return ExitCode.OK
    except DashboardError as err:
        print(f"오류: {err}", file=sys.stderr)
        return err.exit_code
    except Exception as err:  # A bug: report where, but not the message, which may hold a cell value.
        frame = traceback.extract_tb(err.__traceback__)[-1]
        print(f"예상하지 못한 오류: {type(err).__name__} at {Path(frame.filename).name}:{frame.lineno}", file=sys.stderr)
        return ExitCode.UNEXPECTED


if __name__ == "__main__":
    sys.exit(main())
