"""TDD test suite for run_attempt.py and select.py (Step 6b of 03-plan.md)."""

from __future__ import annotations

import ast
import datetime
import hashlib
import importlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any

EXP_DIR = Path(__file__).resolve().parents[2]
HARNESS_DIR = EXP_DIR / "harness"
REPO_ROOT = EXP_DIR.parent.parent
ENGINE_DIR = REPO_ROOT / "plugins" / "hr-insight" / "engine"
VENDOR_DIR = ENGINE_DIR / "vendor"
CONFIG_DIR = REPO_ROOT / "plugins" / "hr-insight" / "config"

for _p in (EXP_DIR, ENGINE_DIR, VENDOR_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

_canonical = importlib.import_module("hr_insight.canonical")
canonical_sha256 = _canonical.canonical_sha256


def _col_letter(idx: int) -> str:
    out = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def _make_sheet_xml(headers: list[str], rows: list[list[Any]]) -> str:
    def _cell(ref: str, val: Any) -> str:
        if val is None:
            return ""
        if isinstance(val, bool):
            return f'<c r="{ref}" t="b"><v>{"1" if val else "0"}</v></c>'
        if isinstance(val, (int, float)):
            return f'<c r="{ref}"><v>{val}</v></c>'
        if isinstance(val, (datetime.date, datetime.datetime)):
            iso = val.date().isoformat() if isinstance(val, datetime.datetime) else val.isoformat()
            return f'<c r="{ref}" t="d"><v>{iso}</v></c>'
        escaped = (
            str(val)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        return f'<c r="{ref}" t="inlineStr"><is><t>{escaped}</t></is></c>'

    row_xmls: list[str] = []
    hdr_cells = "".join(_cell(f"{_col_letter(i)}1", h) for i, h in enumerate(headers))
    row_xmls.append(f'<row r="1">{hdr_cells}</row>')
    for r_idx, row in enumerate(rows, start=2):
        cells = "".join(
            _cell(f"{_col_letter(c_idx)}{r_idx}", val)
            for c_idx, val in enumerate(row)
            if val is not None
        )
        row_xmls.append(f'<row r="{r_idx}">{cells}</row>')

    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xmls)}</sheetData>"
        "</worksheet>"
    )


def _write_synthetic_xlsx(
    path: Path,
    sheets_spec: list[tuple[str, list[str], list[list[Any]]]],
) -> Path:
    buf = io.BytesIO()
    ct_parts = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    ]
    sheet_elems: list[str] = []
    wb_rels: list[str] = []
    files: dict[str, bytes | str] = {}

    for idx, (name, headers, rows) in enumerate(sheets_spec, start=1):
        rid = f"rId{idx}"
        sheet_elems.append(f'<sheet name="{name}" sheetId="{idx}" r:id="{rid}"/>')
        wb_rels.append(
            f'<Relationship Id="{rid}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )
        ct_parts.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        files[f"xl/worksheets/sheet{idx}.xml"] = _make_sheet_xml(headers, rows)

    files["[Content_Types].xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + "".join(ct_parts)
        + "</Types>"
    )
    files["_rels/.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    files["xl/workbook.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<workbookPr date1904="0"/>'
        "<sheets>" + "".join(sheet_elems) + "</sheets>"
        "</workbook>"
    )
    files["xl/_rels/workbook.xml.rels"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(wb_rels)
        + "</Relationships>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname, data in files.items():
            zf.writestr(fname, data.encode("utf-8") if isinstance(data, str) else data)
    path.write_bytes(buf.getvalue())
    return path


def _build_prereg_and_hashes(
    tmp_dir: Path,
    *,
    outer_folds: int = 3,
    outer_repeats: int = 2,
    inner_folds: int = 2,
    max_attempts: int = 12,
    riley_180: float = 10.0,
    riley_90: float = 10.0,
) -> tuple[Path, Path]:
    base = json.loads((EXP_DIR / "preregistration.json").read_text(encoding="utf-8"))
    base["cv"] = {
        "outer_folds": outer_folds,
        "outer_repeats": outer_repeats,
        "inner_folds": inner_folds,
    }
    base["max_attempts"] = max_attempts
    base["riley_budget"] = {"180": riley_180, "90": riley_90}
    for att in base["attempts"]:
        if att.get("horizon_days") == 180:
            att["riley_budget"] = riley_180
        elif att.get("horizon_days") == 90:
            att["riley_budget"] = riley_90

    prereg_path = tmp_dir / "preregistration.json"
    prereg_path.write_text(json.dumps(base, indent=2), encoding="utf-8")
    prereg_sha = hashlib.sha256(prereg_path.read_bytes()).hexdigest()

    hashes_path = tmp_dir / "holdout-hashes.json"
    hashes_path.write_text(
        json.dumps(
            {
                "preregistration_sha256": prereg_sha,
                "holdouts": {
                    "H_realistic": "1" * 64,
                    "H_null": "2" * 64,
                    "H_shift": "3" * 64,
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return prereg_path, hashes_path


def _build_signal_rich_workbook(
    path: Path,
    *,
    n_active: int = 40,
    n_on_leave: int = 2,
    include_label_disagreement: bool = False,
    include_surveys: bool = True,
) -> Path:
    """Build a synthetic labeled workbook with clear multi-signal voluntary exit separation."""
    as_of = datetime.date(2026, 4, 30)
    emp_rows: list[list[Any]] = []
    comp_rows: list[list[Any]] = []
    promo_rows: list[list[Any]] = []
    perf_rows: list[list[Any]] = []
    att_rows: list[list[Any]] = []
    action_rows: list[list[Any]] = []
    label_rows: list[list[Any]] = []
    survey_resp_rows: list[list[Any]] = []
    survey_ans_rows: list[list[Any]] = []

    months = [
        "2025-05", "2025-06", "2025-07", "2025-08", "2025-09", "2025-10",
        "2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04",
    ]

    for idx in range(n_active):
        eid = f"E{idx + 1:03d}"
        high_risk = idx < (n_active // 2)
        very_high = idx < (n_active // 4)
        team = "영업1팀" if idx % 2 == 0 else "개발1팀"
        hire_date = datetime.date(2025, 9, 1) if high_risk else datetime.date(2021, 3, 1)
        tenure = 0.66 if high_risk else 5.16
        rating = "A" if high_risk else "B"
        emp_type = "정규직" if idx != n_active - 1 else "계약직"
        contract_end = datetime.date(2026, 7, 1) if emp_type == "계약직" else None
        salary = 4200 if high_risk else 6500

        emp_rows.append(
            [
                eid, as_of, f"직원{idx + 1}", "사업부", team, "영업", 3, "과장",
                "매니저", "주간", emp_type, contract_end, "재직", salary,
                hire_date, tenure, 30, 15, 5, rating,
            ]
        )

        # Compensation: high_risk gets low raise + low band position
        comp_rows.append(
            [
                f"C{idx + 1:03d}", eid, datetime.date(2026, 1, 1), None, salary,
                "B3", 5000, 7000, "정기인상", 1.0 if high_risk else 6.0,
                datetime.date(2026, 1, 5),
            ]
        )

        # Promotions: held back for high_risk, promoted for low_risk (real contrast!)
        promo_rows.append(
            [
                f"P{idx + 1:03d}", eid, 2026, 3, 4, True,
                "보류" if high_risk else "승진", "평가",
                datetime.date(2026, 2, 15), datetime.date(2026, 3, 1),
            ]
        )

        # Performance reviews: 2 finalized cycles (drop for high_risk, steady for low_risk)
        perf_rows.append(
            [
                f"R1_{idx}", "2025-H1", eid, "M1", "확정", 4.0, "S", "S",
                datetime.date(2025, 7, 10),
            ]
        )
        perf_rows.append(
            [
                f"R2_{idx}", "2025-H2", eid, "M1", "확정", 3.0 if high_risk else 4.0,
                "A" if high_risk else "S", "A" if high_risk else "S",
                datetime.date(2026, 1, 15),
            ]
        )

        # Attendance: 12 months with absence & overtime spike in last 3-6m for high_risk
        for m_i, ym in enumerate(months):
            if high_risk and m_i >= 9:
                ab = 2.0
                ot = 35.0
            elif high_risk and m_i >= 6:
                ab = 1.0
                ot = 12.0
            elif not high_risk and m_i >= 9:
                ab = 0.0
                ot = 5.0
            else:
                ab = 0.0
                ot = 10.0
            att_rows.append([eid, ym, 20, 20 - ab, ot, 0, ab, 0, 160])

        # Surveys: wave 1 (2025-10) and wave 2 (2026-03)
        if include_surveys:
            for w_id, w_val_eng, w_val_mgr in (
                ("SV1", 4 if high_risk else 4, 4 if high_risk else 4),
                ("SV2", 1 if high_risk else 5, 1 if high_risk else 5),
            ):
                rid = f"RESP_{w_id}_{eid}"
                survey_resp_rows.append([rid, w_id, eid, "응답"])
                survey_ans_rows.append([f"A1_{rid}", rid, f"{w_id}_Q1", eid, w_val_eng])
                survey_ans_rows.append([f"A2_{rid}", rid, f"{w_id}_Q2", eid, w_val_mgr])
                survey_ans_rows.append([f"A3_{rid}", rid, f"{w_id}_Q9", eid, 2 if (w_id == "SV2" and high_risk) else 9])

        # Labels: voluntary exits correlated with high_risk; also include non-voluntary rows
        if include_label_disagreement and idx == n_active - 2:
            # Regular employee marked 계약만료 -> FR-22 disagreement AND coded 0 for voluntary risk!
            label_rows.append(
                [eid, 1, 1, 1, datetime.date(2026, 6, 1), "계약만료", datetime.date(2026, 10, 27), "test"]
            )
        elif idx == n_active - 1:
            # Fixed-term employee marked 계약만료 -> NOT a disagreement, still coded 0 for voluntary risk!
            label_rows.append(
                [eid, 1, 1, 1, datetime.date(2026, 7, 1), "계약만료", datetime.date(2026, 10, 27), "test"]
            )
        elif idx == n_active - 3:
            # Involuntary exit -> coded 0 for voluntary risk!
            label_rows.append(
                [eid, 1, 1, 1, datetime.date(2026, 6, 15), "비자발적", datetime.date(2026, 10, 27), "test"]
            )
        elif high_risk:
            is_90 = 1 if (very_high or idx % 3 == 0) else 0
            ldate = datetime.date(2026, 6, 10) if is_90 else datetime.date(2026, 9, 10)
            label_rows.append(
                [eid, 1, is_90, 1, ldate, "자발적", datetime.date(2026, 10, 27), "test"]
            )
        else:
            label_rows.append(
                [eid, 0, 0, 0, None, None, datetime.date(2026, 10, 27), "test"]
            )

    # Add on-leave employees (must be excluded from active scored cohort under D24)
    for l_idx in range(n_on_leave):
        eid = f"LEAVE{l_idx + 1:02d}"
        emp_rows.append(
            [
                eid, as_of, f"휴직자{l_idx + 1}", "사업부", "영업1팀", "영업", 3, "과장",
                "매니저", "주간", "정규직", None, "휴직", 6000,
                datetime.date(2022, 1, 1), 4.3, 33, 15, 0, "B",
            ]
        )
        label_rows.append(
            [eid, 1, 1, 1, datetime.date(2026, 6, 1), "자발적", datetime.date(2026, 10, 27), "test"]
        )

    # Pre-as-of personnel action so S7b has history
    action_rows.append(
        ["ACT1", "E001", datetime.date(2025, 11, 1), "팀장변경", "영업1팀 팀장변경"]
    )

    sheets_spec: list[tuple[str, list[str], list[list[Any]]]] = [
        (
            "v_employees_current",
            [
                "employee_id", "as_of", "name", "division_name", "org_unit_name",
                "job_family", "grade_level", "grade_title", "role_title",
                "work_schedule", "employment_type", "contract_end_date",
                "employment_status", "base_annual_krw10k", "hire_date",
                "tenure_years", "age", "annual_leave_granted", "annual_leave_used",
                "last_rating",
            ],
            emp_rows,
        ),
        (
            "hr_compensation_history",
            [
                "comp_id", "employee_id", "effective_from", "effective_to",
                "base_annual_krw10k", "pay_band_code", "band_min_krw10k",
                "band_max_krw10k", "change_reason", "change_pct", "recorded_at",
            ],
            comp_rows,
        ),
        (
            "hr_promotion_reviews",
            [
                "promotion_review_id", "employee_id", "review_year", "from_level",
                "to_level", "eligible", "result", "reason", "decided_at", "effective_date",
            ],
            promo_rows,
        ),
        (
            "hr_performance_reviews",
            [
                "review_id", "cycle_id", "employee_id", "reviewer_ref", "status",
                "self_score", "manager_rating", "final_rating", "finalized_at",
            ],
            perf_rows,
        ),
        (
            "v_attendance_monthly",
            [
                "employee_id", "pay_month", "scheduled_days", "attended_days",
                "overtime_hours", "late_count", "absent_days", "sick_days",
                "recognized_hours",
            ],
            att_rows,
        ),
        (
            "hr_personnel_actions",
            ["action_id", "employee_id", "effective_date", "action_type", "description"],
            action_rows,
        ),
        (
            "퇴사라벨",
            [
                "employee_id", "left", "left_any_90d", "left_any_180d",
                "left_date", "left_type", "observed_until", "label_definition",
            ],
            label_rows,
        ),
    ]
    if include_surveys:
        sheets_spec.extend(
            [
                (
                    "hr_surveys",
                    ["survey_id", "closed_at"],
                    [["SV1", datetime.date(2025, 10, 31)], ["SV2", datetime.date(2026, 3, 31)]],
                ),
                (
                    "hr_survey_questions",
                    ["survey_id", "question_id", "seq", "dimension", "scale"],
                    [
                        ["SV1", "SV1_Q1", 1, "몰입", "likert5"],
                        ["SV1", "SV1_Q2", 2, "관리자", "likert5"],
                        ["SV1", "SV1_Q9", 3, "추천의향", "nps0_10"],
                        ["SV2", "SV2_Q1", 1, "몰입", "likert5"],
                        ["SV2", "SV2_Q2", 2, "관리자", "likert5"],
                        ["SV2", "SV2_Q9", 3, "추천의향", "nps0_10"],
                    ],
                ),
                (
                    "hr_survey_responses",
                    ["response_id", "survey_id", "employee_id", "status"],
                    survey_resp_rows,
                ),
                (
                    "hr_survey_answers",
                    ["answer_id", "response_id", "question_id", "employee_id", "value"],
                    survey_ans_rows,
                ),
            ]
        )

    return _write_synthetic_xlsx(path, sheets_spec)


def _make_chained_entry(
    prev_hash: str,
    *,
    attempt_id: str,
    horizon_days: int = 180,
    model_family: str = "M1",
    na_strategy: str = "unscaled",
    survey_scope: str = "aggregate_only",
    oof_auc: float = 0.72,
    oof_auc_ci95: list[float] | None = None,
    oof_brier: float = 0.16,
    oof_cal_slope: float = 0.90,
    sign_stability_min_pct: float = 100.0,
    df_eff_mean: float = 1.0,
    m0_max_feature_energy_share: float | None = None,
    m0_active_fold_pct: float | None = None,
    repeat_metrics: list[dict[str, Any]] | None = None,
    outer_folds: list[dict[str, Any]] | None = None,
    selected_lambdas: list[float] | None = None,
    lambda_median: float | None = None,
) -> dict[str, Any]:
    if oof_auc_ci95 is None:
        oof_auc_ci95 = [max(0.0, oof_auc - 0.08), min(1.0, oof_auc + 0.08)]
    if repeat_metrics is None:
        repeat_metrics = [
            {"repeat": r, "auc": oof_auc, "se": 0.04, "brier": oof_brier}
            for r in range(2)
        ]
    payload: dict[str, Any] = {
        "attempt_id": attempt_id,
        "timestamp_utc": "2026-12-08T10:00:00Z",
        "horizon_days": horizon_days,
        "survey_scope": survey_scope,
        "model_family": model_family,
        "na_strategy": na_strategy,
        "oof_auc": oof_auc,
        "oof_auc_ci95": oof_auc_ci95,
        "oof_brier": oof_brier,
        "oof_cal_slope": oof_cal_slope,
        "sign_stability_min_pct": sign_stability_min_pct,
        "df_eff_mean": df_eff_mean,
        "m0_max_feature_energy_share": m0_max_feature_energy_share,
        "m0_active_fold_pct": m0_active_fold_pct,
        "selected_lambdas": selected_lambdas,
        "lambda_median": lambda_median,
        "repeat_metrics": repeat_metrics,
        "prev_hash": prev_hash,
    }
    if outer_folds is not None:
        payload["outer_folds"] = outer_folds
    payload["line_hash"] = canonical_sha256(payload)
    return payload


def _write_jsonl(path: Path, entries: list[dict[str, Any]]) -> None:
    text = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + ("\n" if entries else "")
    path.write_text(text, encoding="utf-8")


class TestLocksAndLogIntegrity(unittest.TestCase):
    """Lock verification, hash-chained experiments.jsonl tamper detection, and FR-18 cap."""

    def test_refuses_on_missing_or_tampered_lock_before_reading_workbook(self) -> None:
        from harness.run_attempt import run_attempt
        from harness.select import select_from_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(tmp_dir)
            log_path = tmp_dir / "experiments.jsonl"
            nonexistent_xlsx = tmp_dir / "does_not_exist.xlsx"

            # Tamper preregistration.json
            tampered = json.loads(prereg_path.read_text(encoding="utf-8"))
            tampered["seed"] = 999999
            prereg_path.write_text(json.dumps(tampered), encoding="utf-8")

            # Must raise lock error BEFORE opening nonexistent_xlsx
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-01",
                    input_path=nonexistent_xlsx,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )
            self.assertFalse(log_path.exists())

            with self.assertRaises(ValueError):
                select_from_log(
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )

            # Missing hashes file also refused
            hashes_path.unlink()
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-01",
                    input_path=nonexistent_xlsx,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )

    def test_verify_experiments_log_detects_edit_delete_and_reorder(self) -> None:
        from harness.run_attempt import verify_experiments_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            log_path = tmp_dir / "experiments.jsonl"

            e1 = _make_chained_entry("GENESIS", attempt_id="EXP-01", oof_auc=0.71)
            e2 = _make_chained_entry(e1["line_hash"], attempt_id="EXP-02", oof_auc=0.72)
            e3 = _make_chained_entry(e2["line_hash"], attempt_id="EXP-03", oof_auc=0.73)
            _write_jsonl(log_path, [e1, e2, e3])

            verified = verify_experiments_log(log_path)
            self.assertEqual([e["attempt_id"] for e in verified], ["EXP-01", "EXP-02", "EXP-03"])

            # 1. Edit a value in line 2 without updating hashes
            edited = dict(e2)
            edited["oof_auc"] = 0.99
            _write_jsonl(log_path, [e1, edited, e3])
            with self.assertRaises(ValueError):
                verify_experiments_log(log_path)

            # 2. Delete middle line (e2)
            _write_jsonl(log_path, [e1, e3])
            with self.assertRaises(ValueError):
                verify_experiments_log(log_path)

            # 3. Delete first line (e1)
            _write_jsonl(log_path, [e2, e3])
            with self.assertRaises(ValueError):
                verify_experiments_log(log_path)

            # 4. Reorder lines
            _write_jsonl(log_path, [e2, e1, e3])
            with self.assertRaises(ValueError):
                verify_experiments_log(log_path)

            # 5. Blank line injection
            log_path.write_text(
                json.dumps(e1) + "\n\n" + json.dumps(e2) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                verify_experiments_log(log_path)

    def test_hard_refuses_13th_attempt_and_duplicate_attempt_fr18(self) -> None:
        from harness.run_attempt import run_attempt

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(tmp_dir, max_attempts=12)
            log_path = tmp_dir / "experiments.jsonl"
            xlsx_path = _build_signal_rich_workbook(tmp_dir / "synth.xlsx", n_active=30)

            # Write 12 valid chained attempts
            entries: list[dict[str, Any]] = []
            prev = "GENESIS"
            for i in range(1, 13):
                e = _make_chained_entry(prev, attempt_id=f"EXP-{i:02d}")
                entries.append(e)
                prev = e["line_hash"]
            _write_jsonl(log_path, entries)

            # 13th attempt MUST be refused
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-01",
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 12)

            # Duplicate attempt when < 12 also refused
            _write_jsonl(log_path, entries[:1])
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-01",
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )


class TestVoluntaryLabelsAndFR22(unittest.TestCase):
    """Voluntary-only exit label coding (D2/FR-9) and FR-22 label disagreements."""

    def test_extract_voluntary_labels_excludes_involuntary_and_contract_end(self) -> None:
        from harness.run_attempt import extract_voluntary_labels

        active_ids = ("E1", "E2", "E3", "E4", "E5", "E6")
        labels = [
            {"employee_id": "E1", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "자발적"},
            {"employee_id": "E2", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "비자발적"},
            {"employee_id": "E3", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "계약만료"},
            {"employee_id": "E4", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "contract_end"},
            {"employee_id": "E5", "left": 1, "left_any_90d": 0, "left_any_180d": 1, "left_type": "voluntary"},
            {"employee_id": "E6", "left": 0, "left_any_90d": 0, "left_any_180d": 0, "left_type": None},
        ]
        y180 = extract_voluntary_labels(active_ids, labels, horizon_days=180)
        self.assertEqual(y180["y"], [1, 0, 0, 0, 1, 0])
        self.assertEqual(y180["n_voluntary"], 2)
        self.assertEqual(y180["n_involuntary_in_horizon"], 1)
        self.assertEqual(y180["n_contract_end_in_horizon"], 2)

        y90 = extract_voluntary_labels(active_ids, labels, horizon_days=90)
        self.assertEqual(y90["y"], [1, 0, 0, 0, 0, 0])

    def test_fr22_label_disagreement_detected_and_on_leave_excluded(self) -> None:
        from harness.run_attempt import run_attempt, verify_experiments_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(tmp_dir)
            log_path = tmp_dir / "experiments.jsonl"
            xlsx_path = _build_signal_rich_workbook(
                tmp_dir / "fr22.xlsx",
                n_active=30,
                n_on_leave=3,
                include_label_disagreement=True,
            )

            entry = run_attempt(
                "EXP-01",
                input_path=xlsx_path,
                prereg_path=prereg_path,
                hashes_path=hashes_path,
                log_path=log_path,
            )
            self.assertEqual(entry["n_active_scored"], 30)
            self.assertEqual(entry["n_on_leave_excluded"], 3)
            self.assertEqual(entry["label_disagreements"]["regular_with_contract_end_count"], 1)
            self.assertEqual(entry["label_disagreements"]["disagreement_count"], 1)
            self.assertIn("band_ordering", entry)
            self.assertIn("naive_baselines", entry)
            self.assertEqual(len(verify_experiments_log(log_path)), 1)


class TestModelFamiliesAndNestedSelection(unittest.TestCase):
    """End-to-end M0/M1/M2/M3/EXP-09/EXP-12 execution, nested CV selection, D29, and freezing."""

    def test_end_to_end_m1_m0_m2_m3_exp09_exp12_and_freeze(self) -> None:
        from harness.run_attempt import run_attempt, verify_experiments_log
        from harness.select import (
            compute_frozen_model_sha256,
            select_and_freeze,
            select_from_log,
            verify_frozen_model,
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir,
                outer_folds=3,
                outer_repeats=2,
                inner_folds=2,
                riley_180=10.0,
                riley_90=10.0,
            )
            log_path = tmp_dir / "experiments.jsonl"
            xlsx_path = _build_signal_rich_workbook(
                tmp_dir / "full.xlsx",
                n_active=40,
                n_on_leave=2,
                include_surveys=True,
            )

            # EXP-09 must refuse before 180d M1 runs
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-09",
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )

            # EXP-12 must refuse before any eligible default winner exists
            with self.assertRaises(ValueError):
                run_attempt(
                    "EXP-12",
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )

            # Run M1 (EXP-01..03), M0 (EXP-04), M2 (EXP-05), M3 (EXP-08), 90d M1 (EXP-09)
            for aid in ("EXP-01", "EXP-02", "EXP-03", "EXP-04", "EXP-05", "EXP-08", "EXP-09"):
                res = run_attempt(
                    aid,
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )
                self.assertEqual(res["attempt_id"], aid)
                self.assertGreater(len(res["outer_folds"]), 0)
                self.assertIn("inner_summary", res["outer_folds"][0])

            # Check M0 diagnostics
            entries = {e["attempt_id"]: e for e in verify_experiments_log(log_path)}
            m0 = entries["EXP-04"]
            self.assertIsNotNone(m0["m0_pc1_var_explained_pct"])
            self.assertIsInstance(m0["m0_clamped_negative_features"], list)
            self.assertIsNotNone(m0["m0_max_feature_energy_share"])
            self.assertIsNotNone(m0["m0_active_loadings_gt_0_10"])

            # Check M3 inner-CV lambda selection diagnostics
            m3 = entries["EXP-08"]
            self.assertEqual(len(m3["selected_lambdas"]), 6)  # 3 folds * 2 repeats
            self.assertIsNotNone(m3["lambda_median"])
            self.assertGreater(m3["df_eff_mean"], 0.0)

            # Check EXP-09 resolved dynamic NA strategy from best 180d M1
            self.assertIn(entries["EXP-09"]["na_strategy"], ("unscaled", "applicable_normalized", "neutral_imputation"))

            # Run EXP-12 (D18 identified survey opt-in on default winner)
            exp12 = run_attempt(
                "EXP-12",
                input_path=xlsx_path,
                prereg_path=prereg_path,
                hashes_path=hashes_path,
                log_path=log_path,
            )
            self.assertEqual(exp12["survey_scope"], "identified_opt_in")
            self.assertIn("S8a", exp12["feature_ids"])
            self.assertIn("S8b", exp12["feature_ids"])
            self.assertIn("S8c", exp12["feature_ids"])

            # Select without modifying experiments.jsonl
            log_bytes_before = log_path.read_bytes()
            sel = select_from_log(
                prereg_path=prereg_path,
                hashes_path=hashes_path,
                log_path=log_path,
            )
            self.assertEqual(log_path.read_bytes(), log_bytes_before)
            self.assertEqual(sel["status"], "selected")
            self.assertEqual(sel["frozen_horizon"], 180)
            self.assertIsNotNone(sel["nested_cv"])
            self.assertEqual(sel["nested_cv"]["total_outer_folds"], 6)

            # Freeze to temp file and verify schema & SHA-256
            freeze_path = tmp_dir / "scorecard-v1-frozen.json"
            frozen = select_and_freeze(
                input_path=xlsx_path,
                freeze_out=freeze_path,
                prereg_path=prereg_path,
                hashes_path=hashes_path,
                log_path=log_path,
            )
            self.assertTrue(freeze_path.is_file())
            self.assertEqual(log_path.read_bytes(), log_bytes_before)

            verified = verify_frozen_model(freeze_path)
            self.assertEqual(verified["version"], "scorecard-v1")
            self.assertEqual(verified["horizon_days"], 180)
            self.assertIn(verified["family"], ("M0", "M1", "M2", "M3"))
            self.assertIn("features", verified)
            for fkey in ("ids", "directions", "weights", "research_weights", "m2_groups", "standardization", "m0_config"):
                self.assertIn(fkey, verified["features"])
            self.assertIn("calibration_slope", verified)
            self.assertIn("calibration_intercept_fixture", verified)
            self.assertIn("oof_shrinkage", verified)
            self.assertGreaterEqual(verified["oof_shrinkage"], 0.0)
            self.assertLessEqual(verified["oof_shrinkage"], 1.0)
            self.assertEqual(verified["research_attempt"]["attempt_id"], sel["winner"]["attempt_id"])
            self.assertEqual(verified["sha256"], compute_frozen_model_sha256(verified))

            # If EXP-12 was eligible, survey_variant must be populated without nested survey_variant/sha256
            if exp12["eligible"]:
                sv = verified["survey_variant"]
                self.assertIsNotNone(sv)
                self.assertNotIn("survey_variant", sv)
                self.assertNotIn("sha256", sv)
                self.assertEqual(sv["research_attempt"]["attempt_id"], "EXP-12")

            # Tampering frozen file must fail verification
            tampered_frozen = dict(verified)
            tampered_frozen["calibration_slope"] = verified["calibration_slope"] + 0.5
            freeze_path.write_text(json.dumps(tampered_frozen), encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_frozen_model(freeze_path)


class TestSelectionTieRuleD29AndEligibility(unittest.TestCase):
    """Exact tie rule (M1 > M0 > M2 > M3), D29 horizon rule, and nested inner selection."""

    def test_tie_rule_m1_gt_m0_gt_m2_gt_m3_and_displacement_margins(self) -> None:
        from harness.select import select_from_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(tmp_dir)
            log_path = tmp_dir / "experiments.jsonl"

            # Case 1: M3 improves AUC by +0.025 and Brier by -0.008, BUT repeat_win_rate = 0.50 (< 0.70) -> M1 wins tie!
            m1 = _make_chained_entry(
                "GENESIS",
                attempt_id="EXP-01",
                model_family="M1",
                oof_auc=0.70,
                oof_brier=0.18,
                repeat_metrics=[
                    {"repeat": 0, "auc": 0.70, "se": 0.04, "brier": 0.18},
                    {"repeat": 1, "auc": 0.70, "se": 0.04, "brier": 0.18},
                ],
            )
            m3_inconsistent = _make_chained_entry(
                m1["line_hash"],
                attempt_id="EXP-08",
                model_family="M3",
                na_strategy="neutral_imputation",
                oof_auc=0.725,
                oof_brier=0.172,
                df_eff_mean=1.8,
                repeat_metrics=[
                    {"repeat": 0, "auc": 0.76, "se": 0.04, "brier": 0.16},   # win
                    {"repeat": 1, "auc": 0.69, "se": 0.04, "brier": 0.184},  # lose
                ],
            )
            _write_jsonl(log_path, [m1, m3_inconsistent])
            sel_tie = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(sel_tie["winner"]["attempt_id"], "EXP-01")

            # Case 2: M3 passes ALL THREE (+0.025 AUC, -0.008 Brier, 100% repeat win rate) -> M3 displaces M1!
            m3_clear = _make_chained_entry(
                m1["line_hash"],
                attempt_id="EXP-08",
                model_family="M3",
                na_strategy="neutral_imputation",
                oof_auc=0.725,
                oof_brier=0.172,
                df_eff_mean=1.8,
                repeat_metrics=[
                    {"repeat": 0, "auc": 0.725, "se": 0.04, "brier": 0.172},
                    {"repeat": 1, "auc": 0.725, "se": 0.04, "brier": 0.172},
                ],
            )
            _write_jsonl(log_path, [m1, m3_clear])
            sel_win = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(sel_win["winner"]["attempt_id"], "EXP-08")

            # Case 3: M2 disqualified by sign_stability < 95%, M0 disqualified by collapse guard -> M1 wins
            m0_collapsed = _make_chained_entry(
                m1["line_hash"],
                attempt_id="EXP-04",
                model_family="M0",
                na_strategy="neutral_imputation",
                oof_auc=0.80,
                oof_brier=0.12,
                m0_max_feature_energy_share=0.85,  # > 0.70 collapse!
                m0_active_fold_pct=100.0,
            )
            m2_unstable = _make_chained_entry(
                m0_collapsed["line_hash"],
                attempt_id="EXP-05",
                model_family="M2",
                oof_auc=0.82,
                oof_brier=0.11,
                sign_stability_min_pct=80.0,  # < 95.0!
                df_eff_mean=1.9,
            )
            _write_jsonl(log_path, [m1, m0_collapsed, m2_unstable])
            sel_gate = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(sel_gate["winner"]["attempt_id"], "EXP-01")

    def test_d29_horizon_rule_180_first_without_comparing_raw_aucs(self) -> None:
        from harness.select import select_and_freeze, select_from_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir, riley_180=2.21, riley_90=1.67
            )
            log_path = tmp_dir / "experiments.jsonl"

            # 1. Both 180d and 90d eligible, 90d has MUCH higher raw AUC -> D29 MUST pick 180d!
            e180 = _make_chained_entry(
                "GENESIS",
                attempt_id="EXP-01",
                horizon_days=180,
                oof_auc=0.66,
                oof_auc_ci95=[0.54, 0.78],
                oof_brier=0.19,
            )
            e90 = _make_chained_entry(
                e180["line_hash"],
                attempt_id="EXP-09",
                horizon_days=90,
                oof_auc=0.88,
                oof_auc_ci95=[0.75, 0.99],
                oof_brier=0.09,
            )
            _write_jsonl(log_path, [e180, e90])
            res1 = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(res1["status"], "selected")
            self.assertEqual(res1["frozen_horizon"], 180)
            self.assertEqual(res1["winner"]["attempt_id"], "EXP-01")

            # 2. 180d ineligible (ci_low <= 0.50), 90d eligible -> D29 picks 90d!
            e180_fail = _make_chained_entry(
                "GENESIS",
                attempt_id="EXP-01",
                horizon_days=180,
                oof_auc=0.58,
                oof_auc_ci95=[0.48, 0.68],
                oof_brier=0.22,
            )
            e90_ok = _make_chained_entry(
                e180_fail["line_hash"],
                attempt_id="EXP-09",
                horizon_days=90,
                oof_auc=0.72,
                oof_auc_ci95=[0.58, 0.86],
                oof_brier=0.11,
            )
            _write_jsonl(log_path, [e180_fail, e90_ok])
            res2 = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(res2["status"], "selected")
            self.assertEqual(res2["frozen_horizon"], 90)
            self.assertEqual(res2["winner"]["attempt_id"], "EXP-09")

            # 3. Neither eligible (90d exceeds Riley 1.67) -> research failed, fallback_mode=True, freeze refused!
            e90_overbudget = _make_chained_entry(
                e180_fail["line_hash"],
                attempt_id="EXP-11",
                horizon_days=90,
                model_family="M3",
                na_strategy="neutral_imputation",
                oof_auc=0.75,
                oof_auc_ci95=[0.60, 0.90],
                df_eff_mean=1.80,  # > 1.67!
            )
            _write_jsonl(log_path, [e180_fail, e90_overbudget])
            res3 = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            self.assertEqual(res3["status"], "failed")
            self.assertTrue(res3["fallback_mode"])
            self.assertIsNone(res3["frozen_horizon"])

            with self.assertRaises(ValueError):
                select_and_freeze(
                    input_path=tmp_dir / "unused.xlsx",
                    freeze_out=tmp_dir / "frozen.json",
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_path,
                )

    def test_nested_outer_loop_selects_per_outer_fold_from_inner_results(self) -> None:
        from harness.select import select_from_log

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir, outer_folds=2, outer_repeats=1, inner_folds=2, riley_180=2.21
            )
            log_path = tmp_dir / "experiments.jsonl"

            # Construct 2 outer folds where in fold 0 M1 wins inner tie, and in fold 1 M3 cleanly beats M1!
            m1_folds = [
                {
                    "repeat": 0, "fold": 0,
                    "val_indices": [0, 1, 2, 3], "val_y": [1, 1, 0, 0],
                    "val_probs": [0.8, 0.7, 0.3, 0.2], "val_lps": [1.38, 0.84, -0.84, -1.38],
                    "df_eff": 1.0,
                    "inner_summary": {
                        "inner_auc": 0.75, "inner_auc_ci95": [0.60, 0.90], "inner_brier": 0.16,
                        "inner_sign_stability_min_pct": 100.0, "inner_df_eff_mean": 1.0,
                        "inner_m0_max_feature_energy_share": None, "inner_m0_active_fold_pct": None,
                        "inner_fold_aucs": [0.75, 0.75], "inner_fold_briers": [0.16, 0.16],
                    },
                },
                {
                    "repeat": 0, "fold": 1,
                    "val_indices": [4, 5, 6, 7], "val_y": [1, 1, 0, 0],
                    "val_probs": [0.55, 0.45, 0.50, 0.40], "val_lps": [0.2, -0.2, 0.0, -0.4],
                    "df_eff": 1.0,
                    "inner_summary": {
                        "inner_auc": 0.65, "inner_auc_ci95": [0.55, 0.75], "inner_brier": 0.20,
                        "inner_sign_stability_min_pct": 100.0, "inner_df_eff_mean": 1.0,
                        "inner_m0_max_feature_energy_share": None, "inner_m0_active_fold_pct": None,
                        "inner_fold_aucs": [0.65, 0.65], "inner_fold_briers": [0.20, 0.20],
                    },
                },
            ]
            m3_folds = [
                {
                    "repeat": 0, "fold": 0,
                    "val_indices": [0, 1, 2, 3], "val_y": [1, 1, 0, 0],
                    "val_probs": [0.85, 0.75, 0.25, 0.15], "val_lps": [1.73, 1.09, -1.09, -1.73],
                    "df_eff": 1.8,
                    "inner_summary": {
                        "inner_auc": 0.76, "inner_auc_ci95": [0.61, 0.91], "inner_brier": 0.158,  # < 0.02 gain -> tie -> M1!
                        "inner_sign_stability_min_pct": 100.0, "inner_df_eff_mean": 1.8,
                        "inner_m0_max_feature_energy_share": None, "inner_m0_active_fold_pct": None,
                        "inner_fold_aucs": [0.76, 0.76], "inner_fold_briers": [0.158, 0.158],
                    },
                },
                {
                    "repeat": 0, "fold": 1,
                    "val_indices": [4, 5, 6, 7], "val_y": [1, 1, 0, 0],
                    "val_probs": [0.9, 0.85, 0.2, 0.1], "val_lps": [2.2, 1.73, -1.38, -2.2],
                    "df_eff": 1.8,
                    "inner_summary": {
                        "inner_auc": 0.80, "inner_auc_ci95": [0.65, 0.95], "inner_brier": 0.15,  # >= +0.02 & <= -0.005 & 100% -> M3!
                        "inner_sign_stability_min_pct": 100.0, "inner_df_eff_mean": 1.8,
                        "inner_m0_max_feature_energy_share": None, "inner_m0_active_fold_pct": None,
                        "inner_fold_aucs": [0.80, 0.80], "inner_fold_briers": [0.15, 0.15],
                    },
                },
            ]
            e_m1 = _make_chained_entry("GENESIS", attempt_id="EXP-01", model_family="M1", oof_auc=0.70, outer_folds=m1_folds)
            e_m3 = _make_chained_entry(e_m1["line_hash"], attempt_id="EXP-08", model_family="M3", na_strategy="neutral_imputation", oof_auc=0.71, df_eff_mean=1.8, outer_folds=m3_folds)
            _write_jsonl(log_path, [e_m1, e_m3])

            sel = select_from_log(prereg_path=prereg_path, hashes_path=hashes_path, log_path=log_path)
            nested = sel["nested_cv"]
            self.assertEqual(nested["selection_counts_by_attempt"], {"EXP-01": 1, "EXP-08": 1})
            # In fold 0 M1 got AUC 1.0, in fold 1 M3 got AUC 1.0 -> combined nested OOF AUC = 1.0!
            self.assertAlmostEqual(nested["nested_oof_auc"], 1.0, places=9)


class TestFreezingAllFamiliesAndCollapseAndNoLeakage(unittest.TestCase):
    """Freeze verification across M0/M1/M2/M3, OOF shrinkage clamping, M0 collapse, and in-fold isolation."""

    def test_freeze_m0_m2_m3_and_oof_shrinkage_clamping(self) -> None:
        from harness.run_attempt import run_attempt
        from harness.select import select_and_freeze, verify_frozen_model

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir, outer_folds=3, outer_repeats=2, inner_folds=2, riley_180=10.0
            )
            xlsx_path = _build_signal_rich_workbook(tmp_dir / "freeze_all.xlsx", n_active=40)

            # Freeze M0, M2 (applicable_normalized), and M3 individually
            for idx, (aid, expected_fam, oof_slope, expected_shrink) in enumerate(
                [
                    ("EXP-04", "M0", 0.75, 0.75),
                    ("EXP-06", "M2", 1.25, 1.0),
                    ("EXP-08", "M3", -0.20, 0.0),
                ]
            ):
                sub_dir = tmp_dir / f"case_{idx}"
                sub_dir.mkdir()
                log_p = sub_dir / "experiments.jsonl"
                entry = run_attempt(
                    aid,
                    input_path=xlsx_path,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_p,
                )
                # Re-chain with deterministic test oof_cal_slope to check clipping exactness
                entry_mod = dict(entry)
                entry_mod["oof_cal_slope"] = oof_slope
                entry_mod["oof_auc_ci95"] = [0.65, 0.85]
                entry_mod["sign_stability_min_pct"] = 100.0
                if expected_fam == "M0":
                    entry_mod["m0_max_feature_energy_share"] = 0.25
                    entry_mod["m0_active_fold_pct"] = 100.0
                entry_mod["line_hash"] = canonical_sha256(
                    {k: v for k, v in entry_mod.items() if k != "line_hash"}
                )
                _write_jsonl(log_p, [entry_mod])

                freeze_out = sub_dir / f"frozen_{expected_fam}.json"
                out = select_and_freeze(
                    input_path=xlsx_path,
                    freeze_out=freeze_out,
                    prereg_path=prereg_path,
                    hashes_path=hashes_path,
                    log_path=log_p,
                )
                frozen = verify_frozen_model(freeze_out)
                self.assertEqual(frozen["family"], expected_fam)
                self.assertAlmostEqual(frozen["oof_shrinkage"], expected_shrink, places=9)
                self.assertEqual(out["frozen_model"]["sha256"], frozen["sha256"])

                if expected_fam == "M0":
                    self.assertIsNotNone(frozen["features"]["m0_config"])
                    self.assertIn("tol", frozen["features"]["m0_config"])
                    self.assertIn("power_iter_tol", frozen["features"]["m0_config"])
                    self.assertIsNotNone(frozen["features"]["standardization"])
                elif expected_fam == "M2":
                    self.assertIsNotNone(frozen["features"]["m2_groups"])
                    self.assertEqual(
                        set(frozen["features"]["weights"].keys()),
                        {"pay_career", "behaviour_context"},
                    )
                    self.assertAlmostEqual(frozen["calibration_slope"], 1.0, places=9)
                elif expected_fam == "M3":
                    self.assertIsNotNone(frozen["features"]["standardization"])
                    self.assertAlmostEqual(frozen["calibration_slope"], 0.0, places=9)

    def test_m0_collapse_guard_disqualifies_when_few_active_loadings(self) -> None:
        from harness.run_attempt import run_attempt

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir, outer_folds=3, outer_repeats=2, inner_folds=2
            )
            log_path = tmp_dir / "experiments.jsonl"

            # Workbook with ONLY 1 varying signal (S1) and all other signals constant -> M0 PC1 collapses!
            as_of = datetime.date(2026, 4, 30)
            emp_rows = []
            label_rows = []
            for idx in range(24):
                eid = f"C{idx + 1:03d}"
                is_early = idx < 12
                emp_rows.append(
                    [
                        eid, as_of, f"테스트{idx}", "사업부", "영업1팀", "영업", 3, "과장",
                        "매니저", "주간", "정규직", None, "재직", 5000,
                        datetime.date(2025, 10, 1) if is_early else datetime.date(2020, 1, 1),
                        0.5 if is_early else 6.3, 30, 15, 5, "B",
                    ]
                )
                label_rows.append(
                    [eid, 1 if is_early else 0, 1 if is_early else 0, 1 if is_early else 0,
                     datetime.date(2026, 6, 1) if is_early else None,
                     "자발적" if is_early else None, datetime.date(2026, 10, 27), "test"]
                )
            xlsx_path = _write_synthetic_xlsx(
                tmp_dir / "collapse.xlsx",
                [
                    (
                        "v_employees_current",
                        [
                            "employee_id", "as_of", "name", "division_name", "org_unit_name",
                            "job_family", "grade_level", "grade_title", "role_title",
                            "work_schedule", "employment_type", "contract_end_date",
                            "employment_status", "base_annual_krw10k", "hire_date",
                            "tenure_years", "age", "annual_leave_granted", "annual_leave_used",
                            "last_rating",
                        ],
                        emp_rows,
                    ),
                    (
                        "퇴사라벨",
                        [
                            "employee_id", "left", "left_any_90d", "left_any_180d",
                            "left_date", "left_type", "observed_until", "label_definition",
                        ],
                        label_rows,
                    ),
                ],
            )
            entry = run_attempt(
                "EXP-04",
                input_path=xlsx_path,
                prereg_path=prereg_path,
                hashes_path=hashes_path,
                log_path=log_path,
            )
            self.assertFalse(entry["eligible"])
            self.assertLess(entry["m0_active_fold_pct"], 95.0)


class TestCLISubprocessAndStdlib(unittest.TestCase):
    """Verify CLI invocations, non-zero failure exits, and stdlib-only compliance across harness files."""

    def test_cli_run_attempt_and_select_and_freeze(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            prereg_path, hashes_path = _build_prereg_and_hashes(
                tmp_dir, outer_folds=3, outer_repeats=2, inner_folds=2
            )
            log_path = tmp_dir / "experiments.jsonl"
            xlsx_path = _build_signal_rich_workbook(tmp_dir / "cli.xlsx", n_active=30)
            freeze_path = tmp_dir / "frozen.json"

            p1 = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS_DIR / "run_attempt.py"),
                    "EXP-01",
                    "--input", str(xlsx_path),
                    "--prereg", str(prereg_path),
                    "--hashes", str(hashes_path),
                    "--log", str(log_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p1.returncode, 0, p1.stderr + p1.stdout)
            out1 = json.loads(p1.stdout)
            self.assertEqual(out1["attempt_id"], "EXP-01")

            p2 = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS_DIR / "select.py"),
                    "--prereg", str(prereg_path),
                    "--hashes", str(hashes_path),
                    "--log", str(log_path),
                    "--input", str(xlsx_path),
                    "--freeze-out", str(freeze_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p2.returncode, 0, p2.stderr + p2.stdout)
            out2 = json.loads(p2.stdout)
            self.assertEqual(out2["status"], "selected")
            self.assertTrue(freeze_path.is_file())

            # Duplicate attempt via CLI must exit non-zero
            p_dup = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS_DIR / "run_attempt.py"),
                    "EXP-01",
                    "--input", str(xlsx_path),
                    "--prereg", str(prereg_path),
                    "--hashes", str(hashes_path),
                    "--log", str(log_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(p_dup.returncode, 0)

            # Tampered preregistration via CLI select must exit non-zero
            prereg_bad = json.loads(prereg_path.read_text(encoding="utf-8"))
            prereg_bad["seed"] = 123
            prereg_path.write_text(json.dumps(prereg_bad), encoding="utf-8")
            p_tamper = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS_DIR / "select.py"),
                    "--prereg", str(prereg_path),
                    "--hashes", str(hashes_path),
                    "--log", str(log_path),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(p_tamper.returncode, 0)

    def test_ast_stdlib_only_harness(self) -> None:
        allowed = set(sys.stdlib_module_names) | {"harness"}
        for py_file in sorted(HARNESS_DIR.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split(".")[0], allowed, f"{py_file}: {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    self.assertIn(node.module.split(".")[0], allowed, f"{py_file}: {node.module}")

    def test_extract_voluntary_labels_180d_does_not_drop_day91_to_180_when_left_is_90d_only(self) -> None:
        from harness.run_attempt import extract_voluntary_labels

        labels = [
            # Fixture convention: `left` = 1 ONLY for 90d voluntary exits!
            {"employee_id": "E1", "left": 1, "left_any_90d": 1, "left_any_180d": 1, "left_type": "자발적"},
            {"employee_id": "E2", "left": 0, "left_any_90d": 0, "left_any_180d": 1, "left_type": "자발적"},
            {"employee_id": "E3", "left": 0, "left_any_90d": 1, "left_any_180d": 1, "left_type": "비자발적"},
            {"employee_id": "E4", "left": 0, "left_any_90d": 0, "left_any_180d": 1, "left_type": "계약만료"},
            {"employee_id": "E5", "left": 0, "left_any_90d": 0, "left_any_180d": 0, "left_type": None},
        ]
        res180 = extract_voluntary_labels(["E1", "E2", "E3", "E4", "E5"], labels, 180)
        self.assertEqual(res180["y"], [1, 1, 0, 0, 0])
        self.assertEqual(res180["n_voluntary"], 2)
        self.assertEqual(res180["n_involuntary_in_horizon"], 1)
        self.assertEqual(res180["n_contract_end_in_horizon"], 1)

        res90 = extract_voluntary_labels(["E1", "E2", "E3", "E4", "E5"], labels, 90)
        self.assertEqual(res90["y"], [1, 0, 0, 0, 0])
        self.assertEqual(res90["n_voluntary"], 1)
        self.assertEqual(res90["n_involuntary_in_horizon"], 1)
        self.assertEqual(res90["n_contract_end_in_horizon"], 0)


if __name__ == "__main__":
    unittest.main()
