"""Tests for the hr-risk pseudonymizer (mask_input.py) and the result check (check_result.py).

The workbook is the invented four-person one from test_check_input, so the tests run
without the fixture.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from test_check_input import NAMES, PEOPLE, SKILL_REFERENCES, clean, write_workbook

MASK = SKILL_REFERENCES / "mask_input.py"
CHECK_INPUT = SKILL_REFERENCES / "check_input.py"
CHECK_RESULT = SKILL_REFERENCES / "check_result.py"
KEY_HEX = "11" * 32
sys.path.insert(0, str(SKILL_REFERENCES))
import mask_input  # noqa: E402

AS_OF = "2026-04-30"
MEMO_CUT = "기준일 뒤 기록은 쓰지 않았다: hr_performance_reviews 4건, v_attendance_monthly 4건"


def run(script: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-IB", str(script), *map(str, args)], capture_output=True, text=True, timeout=60, check=False)


def cell_texts(path: Path) -> list[str]:
    """Every cell's text in a workbook, read without the code under test."""
    texts: list[str] = []
    with zipfile.ZipFile(path) as book:
        for part in book.namelist():
            if part.startswith("xl/worksheets/"):
                body = book.read(part).decode("utf-8")
                texts += [t.split("</t>")[0] for t in body.split('<t xml:space="preserve">')[1:]]
                texts += [v.split("</v>")[0] for v in body.split("<v>")[1:]]
    return texts


class Masked(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp())
        self.source = self.dir / "src.xlsx"
        write_workbook(self.source, clean())
        self.key = self.dir / "private" / "pseudonym.key"
        self.key.parent.mkdir()
        self.key.write_text(KEY_HEX, encoding="ascii")
        self.out = self.dir / "run" / "00_masked_input.xlsx"
        self.mapping = self.dir / "private" / "r1" / "대응표_202604.csv"

    def tearDown(self) -> None:
        for path in sorted(self.dir.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        self.dir.rmdir()

    def mask(self) -> subprocess.CompletedProcess[str]:
        return run(MASK, self.source, "--out", self.out, "--mapping", self.mapping, "--key", self.key)

    def read_mapping(self) -> dict[str, str]:
        with self.mapping.open(encoding="utf-8", newline="") as handle:
            return {row["사번"]: row["순번ID"] for row in csv.DictReader(handle)}


class MaskInput(Masked):
    def test_passes_and_prints_no_identifier(self) -> None:
        done = self.mask()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("되돌리면 원본과 같음: 통과", done.stdout)
        for value in (*PEOPLE, *NAMES):
            self.assertNotIn(value, done.stdout + done.stderr)

    def test_copy_holds_no_identifier_and_no_column_outside_the_spec(self) -> None:
        self.mask()
        texts = cell_texts(self.out)
        for value in (*PEOPLE, *NAMES):
            self.assertFalse(any(value in t for t in texts), "an identifier is left in the copy")
        for column in ("name", "review_id", "scheduled_days", "attended_days"):
            self.assertNotIn(column, texts)
        self.assertIn(f"TE-{self.read_mapping()[PEOPLE[0]]}-0", texts)

    def test_input_check_reads_the_copy_like_the_source(self) -> None:
        self.mask()
        source, copy = run(CHECK_INPUT, self.source), run(CHECK_INPUT, self.out)
        self.assertEqual((copy.returncode, copy.stdout), (source.returncode, source.stdout))

    def test_order_follows_the_keyed_hash(self) -> None:
        self.mask()
        key = bytes.fromhex(KEY_HEX)
        ordered = sorted(PEOPLE, key=lambda p: hmac.new(key, p.encode(), hashlib.sha256).digest())
        self.assertEqual(self.read_mapping(), {p: f"E{i:03d}" for i, p in enumerate(ordered, 1)})

    def test_private_files_are_owner_only_and_a_missing_key_is_created(self) -> None:
        self.key.unlink()
        self.assertEqual(self.mask().returncode, 0)
        for path in (self.key, self.mapping):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(len(bytes.fromhex(self.key.read_text(encoding="ascii").strip())), 32)

    def test_existing_output_is_not_overwritten(self) -> None:
        self.out.parent.mkdir()
        self.out.write_bytes(b"old")
        done = self.mask()
        self.assertEqual(done.returncode, 4)
        self.assertEqual(self.out.read_bytes(), b"old")
        self.assertFalse(self.mapping.exists())

    def test_failed_check_deletes_what_was_written(self) -> None:
        failing = [mask_input.Check("되돌리면 원본과 같음", False, "다른 칸 1")]
        args = [str(self.source), "--out", str(self.out), "--mapping", str(self.mapping), "--key", str(self.key)]
        with mock.patch.object(mask_input, "verify", return_value=failing), redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(mask_input.main(args), 4)
        self.assertIn("되돌리면 원본과 같음: 실패", printed.getvalue())
        self.assertFalse(self.out.exists())
        self.assertFalse(self.mapping.exists())

    def test_verify_finds_a_changed_value(self) -> None:
        spec = json.loads(mask_input.ci.SPEC_FILE.read_text(encoding="utf-8"))["시트"]
        sheets, _, styles = mask_input.read_source(self.source, spec)
        mapping = mask_input.assign(mask_input.collect_ids(sheets), bytes.fromhex(KEY_HEX))
        embedded = mask_input.pseudonymize(sheets, mapping)
        number, row = sheets[1].rows[0]
        row[-1] = mask_input.Cell(1.0 + float(row[-1].value), None) if isinstance(row[-1].value, float) else mask_input.Cell("x", None)
        self.out.parent.mkdir()
        mask_input.write_copy(self.out, sheets, styles)
        checks = mask_input.verify(self.source, self.out, mask_input.sha256(self.source), sheets, mapping, embedded, set(NAMES), spec)
        self.assertEqual({c.name: c.ok for c in checks}["되돌리면 원본과 같음"], False)


class CheckResult(Masked):
    def setUp(self) -> None:
        super().setUp()
        self.mask()
        self.ids = sorted(self.read_mapping().values())
        self.result = self.dir / "run" / "결과.xlsx"
        self.analyst = self.dir / "run" / "01_analyst.json"
        self.write_result(["상", "중", "하", "판단 불가"], MEMO_CUT)
        self.analyst.write_text(json.dumps({"as_of": AS_OF, "total": 4, "high": 1, "mid": 1, "low": 1, "unclassified": 1}), encoding="utf-8")

    def write_result(self, grades: list[str], memo: str, ids: list[str] | None = None) -> None:
        self.result.unlink(missing_ok=True)
        rows = [{"순번ID": i, "등급": g} for i, g in zip(ids or self.ids, grades, strict=True)]
        sheets = {name: [{"a": 1}] for name in ("직원별_지표", "조직별_위험", "조직별_지표", "지표_정의")}
        sheets["직원별_위험"] = rows
        sheets["분석메모"] = [{"단계": "1. 입력", "내용": f"기준일 {AS_OF}, 대상 4명"}, {"단계": "4. 검증", "내용": memo}]
        write_workbook(self.result, sheets)

    def check(self, *extra: object) -> subprocess.CompletedProcess[str]:
        return run(CHECK_RESULT, "--result", self.result, "--input", self.out, "--analyst", self.analyst, *extra)

    def test_matching_result_passes(self) -> None:
        done = self.check("--source", self.source, "--private", self.mapping.parent)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_grade_counts_must_match_the_json(self) -> None:
        self.write_result(["상", "상", "하", "판단 불가"], MEMO_CUT)
        self.assertIn("등급 수: 실패", self.check().stdout)

    def test_every_input_person_appears_once(self) -> None:
        self.write_result(["상", "중", "하", "판단 불가"], MEMO_CUT, ids=[*self.ids[:3], self.ids[0]])
        self.assertIn("직원: 실패", self.check().stdout)

    def test_as_of_must_agree(self) -> None:
        self.analyst.write_text(json.dumps({"as_of": "2026-03-31", "total": 4, "high": 1, "mid": 1, "low": 1, "unclassified": 1}), encoding="utf-8")
        self.assertIn("기준일: 실패", self.check().stdout)

    def test_memo_must_report_records_after_the_base_date(self) -> None:
        self.write_result(["상", "중", "하", "판단 불가"], "기준일 뒤 기록은 쓰지 않았다")
        self.assertIn("기준일 뒤 기록: 실패", self.check().stdout)

    def test_source_identifiers_left_in_the_run_folder_are_found(self) -> None:
        (self.dir / "run" / "01_summary.md").write_text(f"{NAMES[1]}님 확인", encoding="utf-8")
        (self.dir / "run" / "dashboard.html").write_text(f"<td>{PEOPLE[2]}</td>", encoding="utf-8")
        done = self.check("--source", self.source)
        self.assertIn("원본 사번과 이름: 실패", done.stdout)
        self.assertIn("01_summary.md 사번 0건 이름 1건", done.stdout)
        self.assertIn("dashboard.html 사번 1건 이름 0건", done.stdout)
        for value in (*PEOPLE, *NAMES):
            self.assertNotIn(value, done.stdout)

    def test_digits_glued_to_other_digits_are_not_an_identifier(self) -> None:
        (self.dir / "run" / "note.md").write_text(f"번호 {PEOPLE[0]}5, 코드 A{PEOPLE[1]}", encoding="utf-8")
        self.assertIn("원본 사번과 이름: 통과", self.check("--source", self.source).stdout)

    def test_scan_folder_with_no_readable_file_fails(self) -> None:
        logs = self.dir / "logs"
        logs.mkdir()
        (logs / "agent.jsonl").write_text(f"{NAMES[1]}님 확인", encoding="utf-8")
        done = self.check("--source", self.source, "--scan", logs)
        self.assertIn("원본 사번과 이름: 실패", done.stdout)
        self.assertIn("logs 폴더에서 읽은 파일 0개", done.stdout)
        missing = self.check("--source", self.source, "--scan", self.dir / "no-such-folder")
        self.assertIn("no-such-folder 폴더에서 읽은 파일 0개", missing.stdout)

    def test_private_folder_holds_only_the_mapping(self) -> None:
        (self.mapping.parent / "_names.json").write_text("[]", encoding="utf-8")
        self.assertIn("대응표 폴더: 실패", self.check("--private", self.mapping.parent).stdout)


if __name__ == "__main__":
    unittest.main()
