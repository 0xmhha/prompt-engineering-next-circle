"""Build dashboard inputs from the committed synthetic HR workbook, for tests and evals.

Writes, into --to:
    퇴직위험결과_202604.xlsx     a result workbook laid out as analyze-hr-attrition-risk writes it
    private/id_map.csv           pseudonym -> employee number
    hr_fixture_2026-04-30.xlsx   a copy of the synthetic HR workbook

Result workbooks are gitignored (*.xlsx) except under fixtures/synthetic/, so the
evals build theirs at run time. The scores come from scripts/indicators.py; that the
model-run analysis gives the same scores is checked separately (see the plan, section 13).

Usage:
    python3 -B build_inputs.py --to <folder> [--break-one] [--no-hr] [--no-summary]

    --break-one   give P-001 a different grade and score, so the check must fail (exit 3)
    --no-hr       leave out the HR workbook and id_map.csv (result workbook alone)
    --no-summary  leave out the 요약 sheet
"""

import argparse
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

from indicators import compute  # noqa: E402
from inputs import read_hr_workbook  # noqa: E402
from xlsx_read import read_grids  # noqa: E402

FIXTURE = HERE.parents[2] / "fixtures" / "synthetic" / "hr_fixture_2026-04-30.xlsx"
RESULT_NAME = "퇴직위험결과_202604.xlsx"


def _col(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def _sheet_xml(rows: list[list]) -> str:
    out = []
    for r, row in enumerate(rows, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{_col(c)}{r}"
            if value is None or value == "":
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cells.append(f'<c r="{ref}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(out)}</sheetData></worksheet>'
    )


def write_xlsx(path: Path, sheets: dict[str, list[list]]) -> None:
    """Write a minimal .xlsx with inline strings, using the standard library only."""
    names = list(sheets)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                      for i in range(1, len(names) + 1))
            + "</Types>")
        z.writestr("_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>")
        z.writestr("xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
            + "".join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, start=1))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            + "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                      for i in range(1, len(names) + 1))
            + "</Relationships>")
        for i, name in enumerate(names, start=1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(sheets[name]))


def _pct(part: int, whole: int) -> str:
    return f"{part * 100 / whole:.1f}%" if whole else "0.0%"


def build(to: Path, *, break_one: bool = False, with_hr: bool = True, with_summary: bool = True) -> Path:
    """Write the inputs into `to` and return the result workbook's path."""
    to.mkdir(parents=True, exist_ok=True)
    comp = compute(read_hr_workbook(FIXTURE))
    people = sorted(comp.people.values(), key=lambda p: (-p.score, p.employee_id))
    pids = {p.employee_id: f"P-{i:03d}" for i, p in enumerate(people, start=1)}

    staff = [["가명ID", "본부", "팀", "점수", "등급", "근거"]]
    for p in people:
        staff.append([pids[p.employee_id], p.division, p.team, p.score, p.grade, ", ".join(p.hits)])
    if break_one:
        staff[1][3], staff[1][4] = 1, "하"

    teams: dict[tuple[str, str], Counter] = {}
    for p in people:
        teams.setdefault((p.division, p.team), Counter())[p.grade] += 1
    org = [["본부", "팀", "인원", "상", "중", "하"]]
    org += [[d, t, sum(c.values()), c["상"], c["중"], c["하"]] for (d, t), c in sorted(teams.items())]

    sheets = {"직원": staff, "조직": org}
    if with_summary:
        labels = read_grids(FIXTURE, only={"퇴사라벨"})["퇴사라벨"]
        header = labels[0]
        rec = {row[header.index("employee_id")]: dict(zip(header, row)) for row in labels[1:] if row}
        # Check rule of the analysis SKILL.md, step 4: company-initiated leavers are left out;
        # a leaver is a voluntary exit up to observed_until.
        valid = [p for p in people if rec[p.employee_id].get("left_type") not in ("비자발적", "계약만료")]
        left = lambda p: rec[p.employee_id].get("left_type") == "자발적"  # noqa: E731
        leavers = [p for p in valid if left(p)]
        high = [p for p in valid if p.grade == "상"]
        caught = sum(1 for p in leavers if p.grade in ("상", "중"))
        grades = Counter(p.grade for p in people)
        sheets["요약"] = [["항목", "값"],
            ["기준일", comp.reference_date.isoformat()],
            ["기준일 인원", len(people) + comp.not_scored],
            ["대상 아님", comp.not_scored],
            ["상", grades["상"]], ["중", grades["중"]], ["하", grades["하"]],
            ["제외한 근태 행", comp.dropped_attendance_rows],
            ["제외한 평가 행", comp.dropped_review_rows],
            ["검증 인원", len(valid)],
            ["퇴사자", len(leavers)],
            ["전체 퇴사율", _pct(len(leavers), len(valid))],
            ["상·중 포착", f"{caught}/{len(leavers)}명 ({_pct(caught, len(leavers))})"],
            ["상 등급 퇴사자", f"{sum(map(left, high))}/{len(high)}명"],
            ["하 등급 퇴사자", sum(1 for p in leavers if p.grade == "하")],
            ["상 등급 잔류자", sum(1 for p in high if not left(p))]]

    result = to / RESULT_NAME
    write_xlsx(result, sheets)
    if with_hr:
        (to / "private").mkdir(mode=0o700, exist_ok=True)
        lines = ["가명ID,사번"] + [f"{pids[p.employee_id]},{p.employee_id}" for p in people]
        (to / "private" / "id_map.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        shutil.copyfile(FIXTURE, to / FIXTURE.name)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--to", required=True)
    parser.add_argument("--break-one", action="store_true")
    parser.add_argument("--no-hr", action="store_true")
    parser.add_argument("--no-summary", action="store_true")
    args = parser.parse_args()
    build(Path(args.to), break_one=args.break_one, with_hr=not args.no_hr, with_summary=not args.no_summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
