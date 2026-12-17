#!/usr/bin/env python3
"""Single CLI entry point for the HR Insight engine."""

from __future__ import annotations

import sys

MIN_PYTHON = (3, 11)


def check_python_version(version_info=None) -> int:
    """Verify Python >= 3.11; print install guidance to stderr and return 3 if older."""
    ver = sys.version_info if version_info is None else version_info
    if tuple(ver[:2]) < MIN_PYTHON:
        found = ".".join(str(x) for x in ver[:3])
        sys.stderr.write(
            f"Error: HR Insight requires Python 3.11 or later (found {found}).\n"
            "Please install a supported Python without auto-downloading:\n"
            "  - Official installer: https://www.python.org/downloads/\n"
            "  - Homebrew (macOS): brew install python@3.12\n"
        )
        return 3
    return 0


if check_python_version() != 0:
    sys.exit(3)

import argparse
import datetime
import getpass
import hashlib
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

_ENGINE_DIR = Path(__file__).resolve().parent
_VENDOR_DIR = _ENGINE_DIR / "vendor"
_PLUGIN_ROOT = _ENGINE_DIR.parent
_CONFIG_DIR = _PLUGIN_ROOT / "config"

for _sys_dir in (_ENGINE_DIR, _VENDOR_DIR):
    _dir_str = str(_sys_dir)
    if _dir_str not in sys.path:
        sys.path.insert(0, _dir_str)

from hr_insight.aggregate import compute_aggregates  # noqa: E402
from hr_insight.audit_html import audit_hr_html, audit_org_html  # noqa: E402
from hr_insight.auditlog import AuditLogError, append_audit_entry  # noqa: E402
from hr_insight.canonical import canonical_json_bytes  # noqa: E402
from hr_insight.cut import AsOfAssertionError, AsOfMismatchError, apply_as_of_cut  # noqa: E402
from hr_insight.fairness import run_fairness_audit  # noqa: E402
from hr_insight.features import SIGNAL_REGISTRY, compute_features  # noqa: E402
from hr_insight.limits import check_limits, load_limits  # noqa: E402
from hr_insight.load import LoadError, load_tables, read_exclude_ids_file  # noqa: E402
from hr_insight.mapping import (  # noqa: E402
    MappingError,
    resolve_mapping,
    write_mapping_template,
)
from hr_insight.model import (  # noqa: E402
    ModelDevModeRequiredError,
    ModelVerificationError,
    load_and_verify_model_gate,
    score_production_cohort,
)
from hr_insight.narrative import validate_org_narrative, validate_phrase_table  # noqa: E402
from hr_insight.quality import run_quality_audit  # noqa: E402
from hr_insight.render import (  # noqa: E402
    build_hr_payload,
    render_fallback_dashboard,
    render_hr_dashboard,
    render_org_dashboard,
    render_org_with_narrative,
)
from hr_insight.summary import build_safe_summary  # noqa: E402
from hr_insight.xlsx import (  # noqa: E402
    XlsxFormatError,
    XlsxSecurityError,
    inspect_workbook,
    read_workbook,
)

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_INPUT_ERROR = 2
EXIT_RUNTIME_TOO_OLD = 3
EXIT_SAFETY_FAILED = 4

_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")


class _CliInputError(ValueError):
    """Raised on CLI argument or user-input validation failures (exit 2)."""


class _JsonArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that emits JSON errors on stdout so callers always receive valid JSON."""

    def error(self, message: str) -> None:  # type: ignore[override]
        raise _CliInputError(message)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_os_user() -> str:
    try:
        user = getpass.getuser()
        return user.strip() or "unknown"
    except Exception:
        return "unknown"


def _parse_iso_date(raw: str, label: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(str(raw).strip())
    except ValueError as exc:
        raise _CliInputError(f"Invalid {label} date (expected YYYY-MM-DD): {raw!r}") from exc


def _write_staged_text(
    directory: Path,
    prefix: str,
    suffix: str,
    content: str,
    *,
    mode: int | None = None,
) -> Path:
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=str(directory))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _write_staged_bytes(
    directory: Path,
    prefix: str,
    suffix: str,
    content: bytes,
    *,
    mode: int | None = None,
) -> Path:
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=str(directory))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def _cleanup_staged(paths: list[tuple[Path, Path]]) -> None:
    for tmp_path, _ in paths:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def _check_runtime_limits(
    limits_path: Path,
    subcommand: str,
    elapsed_seconds: float,
    *,
    explicit: bool,
) -> list[dict[str, Any]]:
    if not limits_path.exists():
        if explicit:
            raise FileNotFoundError(f"Limits config file not found: {limits_path}")
        return []
    cfg = load_limits(limits_path)
    return check_limits(
        limits_config=cfg,
        subcommand=subcommand,
        elapsed_seconds=elapsed_seconds,
    )


def verify_vendor(vendor_dir: Path | None = None) -> dict[str, Any]:
    """Compare vendored pii_masker files against VENDOR.sha256 and detect extra/missing files."""
    base_dir = (_VENDOR_DIR if vendor_dir is None else Path(vendor_dir)).resolve()
    manifest_path = base_dir / "VENDOR.sha256"
    pkg_dir = base_dir / "pii_masker"

    if not manifest_path.is_file():
        return {
            "ok": False,
            "verified_count": 0,
            "mismatched": [],
            "missing": ["VENDOR.sha256"],
            "extra": [],
            "error": f"Missing vendor manifest: {manifest_path}",
        }
    if not pkg_dir.is_dir():
        return {
            "ok": False,
            "verified_count": 0,
            "mismatched": [],
            "missing": ["pii_masker/"],
            "extra": [],
            "error": f"Missing vendored package directory: {pkg_dir}",
        }

    pkg_resolved = pkg_dir.resolve()
    expected: dict[Path, str] = {}
    malformed: list[str] = []

    for lineno, raw_line in enumerate(
        manifest_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _SHA256_LINE_RE.match(line)
        if not match:
            malformed.append(f"line {lineno}")
            continue
        digest = match.group(1).lower()
        rel_str = match.group(2).strip().replace("\\", "/")
        if rel_str.startswith("./"):
            rel_str = rel_str[2:]
        if not rel_str or rel_str.startswith("/") or ".." in Path(rel_str).parts:
            malformed.append(f"unsafe path at line {lineno}")
            continue
        if rel_str.startswith("pii_masker/"):
            target = (base_dir / rel_str).resolve()
        else:
            target = (pkg_resolved / rel_str).resolve()
        if not target.is_relative_to(pkg_resolved) or target == pkg_resolved:
            malformed.append(f"outside pii_masker at line {lineno}")
            continue
        if target in expected:
            malformed.append(f"duplicate entry at line {lineno}")
            continue
        expected[target] = digest

    if malformed:
        return {
            "ok": False,
            "verified_count": 0,
            "mismatched": [],
            "missing": [],
            "extra": [],
            "error": f"Malformed vendor manifest entries: {', '.join(malformed)}",
        }
    if not expected:
        return {
            "ok": False,
            "verified_count": 0,
            "mismatched": [],
            "missing": [],
            "extra": [],
            "error": "Vendor manifest contains zero file entries",
        }

    actual_files: set[Path] = set()
    for p in pkg_resolved.rglob("*"):
        if not p.is_file():
            continue
        if "__pycache__" in p.parts or p.name == ".DS_Store" or p.suffix in (".pyc", ".pyo"):
            continue
        actual_files.add(p.resolve())

    missing: list[str] = []
    mismatched: list[str] = []
    verified_count = 0

    for target, exp_digest in sorted(expected.items(), key=lambda kv: str(kv[0])):
        rel_label = str(target.relative_to(base_dir))
        if target not in actual_files:
            missing.append(rel_label)
            continue
        actual_digest = _sha256_file(target)
        if actual_digest != exp_digest:
            mismatched.append(rel_label)
        else:
            verified_count += 1

    extra = sorted(
        str(p.relative_to(base_dir)) for p in actual_files if p not in expected
    )
    ok = not missing and not mismatched and not extra
    return {
        "ok": ok,
        "verified_count": verified_count,
        "mismatched": mismatched,
        "missing": missing,
        "extra": extra,
        "error": None if ok else "Vendor integrity verification failed",
    }


def _emit_json(payload: dict[str, Any], exit_code: int) -> int:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return exit_code


def _build_parser() -> _JsonArgumentParser:
    parser = _JsonArgumentParser(
        prog="run.py",
        description="HR Insight deterministic engine CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_JsonArgumentParser)

    p_inspect = sub.add_parser("inspect", help="Inspect workbook schema and counts")
    p_inspect.add_argument("xlsx", help="Path to .xlsx workbook")

    p_map = sub.add_parser("map", help="Resolve column mappings for a workbook")
    p_map.add_argument("xlsx", help="Path to .xlsx workbook")
    p_map.add_argument("--mapping", default=None, help="Optional user mapping JSON")
    p_map.add_argument(
        "--out-template",
        default=None,
        help="Optional output path for unmapped column template JSON",
    )
    p_map.add_argument(
        "--aliases",
        default=str(_CONFIG_DIR / "aliases.json"),
        help="Path to aliases.json",
    )
    p_map.add_argument(
        "--fixture-mapping",
        default=str(_CONFIG_DIR / "mapping-fixture.json"),
        help="Path to mapping-fixture.json",
    )

    p_vendor = sub.add_parser("verify-vendor", help="Verify vendored pii_masker SHA-256")
    p_vendor.add_argument(
        "--vendor-dir",
        default=None,
        help="Optional vendor directory override",
    )

    p_build = sub.add_parser("build", help="Run full deterministic pipeline to safe summary & dashboards")
    p_build.add_argument("--input", required=True, help="Path to .xlsx workbook")
    p_build.add_argument("--as-of", required=True, help="As-of date (YYYY-MM-DD)")
    p_build.add_argument("--annual-rate", required=True, type=float, help="Annual voluntary turnover rate in (0, 1)")
    p_build.add_argument("--mapping", default=None, help="Optional user mapping JSON")
    p_build.add_argument(
        "--survey-identified",
        default="no",
        choices=("yes", "no"),
        help="Whether individual survey responses are explicitly identified with analytics purpose disclosed (yes|no)",
    )
    p_build.add_argument("--out", required=True, help="Output directory")
    p_build.add_argument("--state-dir", default=None, help="State directory for audit.jsonl")
    p_build.add_argument("--exclude-ids", default=None, help="Path to local file of objecting employee IDs (D31)")
    p_build.add_argument("--hr-file", action="store_true", help="Also generate HR-only local dashboard (requires --purpose)")
    p_build.add_argument("--purpose", default=None, help="Stated purpose recorded in audit log (required with --hr-file)")
    p_build.add_argument("--dev", action="store_true", help="Allow unvalidated model when holdout-result.json is missing")
    p_build.add_argument(
        "--strict-suppress",
        action="store_true",
        help="Apply k=5 primary and complementary suppression (disabled by default for HR-internal use per D33)",
    )
    p_build.add_argument(
        "--model",
        default=str(_CONFIG_DIR / "model" / "scorecard-v1-frozen.json"),
        help="Path to frozen model artifact JSON",
    )
    p_build.add_argument(
        "--holdout-result",
        default=str(_CONFIG_DIR / "model" / "holdout-result.json"),
        help="Path to holdout-result.json",
    )
    p_build.add_argument("--limits", default=None, help="Optional path to limits.json")
    p_build.add_argument("--aliases", default=str(_CONFIG_DIR / "aliases.json"), help="Path to aliases.json")
    p_build.add_argument(
        "--fixture-mapping",
        default=str(_CONFIG_DIR / "mapping-fixture.json"),
        help="Path to mapping-fixture.json",
    )
    p_build.add_argument("--phrases", default=str(_CONFIG_DIR / "phrases.ko.json"), help="Path to phrases.ko.json")
    p_build.add_argument(
        "--forbidden",
        default=str(_CONFIG_DIR / "forbidden-phrases.json"),
        help="Path to forbidden-phrases.json",
    )

    p_render = sub.add_parser("render-org", help="Validate LLM narrative and atomically insert into org HTML")
    p_render.add_argument("--org-html", required=True, help="Path to built org-dashboard.html")
    p_render.add_argument("--safe-summary", required=True, help="Path to safe_summary.json")
    p_render.add_argument("--narrative", required=True, help="Path to Korean narrative text file")
    p_render.add_argument("--state-dir", default=None, help="State directory for audit.jsonl")
    p_render.add_argument("--limits", default=None, help="Optional path to limits.json")
    p_render.add_argument("--as-of", default=None, help="Optional as-of date override (YYYY-MM-DD)")
    p_render.add_argument("--out", default=None, help="Optional output path (defaults to in-place --org-html)")
    p_render.add_argument(
        "--forbidden",
        default=str(_CONFIG_DIR / "forbidden-phrases.json"),
        help="Path to forbidden-phrases.json",
    )

    p_audit = sub.add_parser("audit-html", help="Run post-build HTML auditor on an organization dashboard")
    p_audit.add_argument("html_path", help="Path to HTML file to audit")
    p_audit.add_argument("--as-of", default=None, help="Expected as-of date (YYYY-MM-DD)")
    p_audit.add_argument("--fallback", action="store_true", help="Assert fallback-mode rules (FR-38)")

    return parser


def _run_build(args: argparse.Namespace, started: float) -> tuple[dict[str, Any], int]:
    if args.hr_file and (args.purpose is None or not str(args.purpose).strip()):
        raise _CliInputError("--purpose is required whenever --hr-file is specified (FR-49).")

    as_of_date = _parse_iso_date(args.as_of, "--as-of")
    annual_rate = float(args.annual_rate)
    if not math.isfinite(annual_rate) or annual_rate <= 0.0 or annual_rate >= 1.0:
        raise _CliInputError(f"--annual-rate must be strictly between 0 and 1, got {args.annual_rate!r}")

    input_path = Path(args.input)
    if not input_path.is_file():
        raise FileNotFoundError(f"Workbook not found: {input_path}")

    user_map = Path(args.mapping) if args.mapping else None
    if user_map is not None and not user_map.is_file():
        raise MappingError(f"User mapping file not found: {user_map}")

    exclude_ids: set[str] | None = None
    if args.exclude_ids:
        ex_path = Path(args.exclude_ids)
        if not ex_path.is_file():
            raise FileNotFoundError(f"Exclude-IDs file not found: {ex_path}")
        exclude_ids = read_exclude_ids_file(ex_path)

    phrases_path = Path(args.phrases)
    if not phrases_path.is_file():
        raise FileNotFoundError(f"Phrases table not found: {phrases_path}")
    phrases_cfg = json.loads(phrases_path.read_text(encoding="utf-8"))

    survey_id_bool = str(args.survey_identified).lower() == "yes"
    input_sha256 = _sha256_file(input_path)
    build_time_utc = _utc_now_iso()
    os_user = _safe_os_user()

    inspect_report = inspect_workbook(input_path)
    mapping_res = resolve_mapping(
        inspect_report,
        aliases_path=Path(args.aliases),
        fixture_mapping_path=Path(args.fixture_mapping),
        user_mapping_path=user_map,
    )
    wb_data = read_workbook(input_path)
    loaded = load_tables(
        wb_data,
        mapping_res,
        exclude_ids=exclude_ids,
        include_labels=False,
        survey_identified=survey_id_bool,
    )
    if not loaded.tables.get("employees_current"):
        raise LoadError("No employees_current rows mapped/loaded from workbook.")

    cut_res = apply_as_of_cut(loaded, as_of_date)
    qual_res = run_quality_audit(cut_res, loaded_raw_tables=loaded.tables)
    if not qual_res.active_employee_ids:
        raise LoadError("Zero active employees remain after excluding on-leave and objecting employees.")

    gate_state = load_and_verify_model_gate(
        args.model,
        args.holdout_result,
        dev_mode=bool(args.dev),
        survey_identified=survey_id_bool,
    )
    is_fallback = gate_state.mode == "fallback"

    if args.hr_file and not is_fallback:
        expected_ids = [spec.id for spec in SIGNAL_REGISTRY]
        phrase_check = validate_phrase_table(phrases_cfg, Path(args.forbidden), expected_ids)
        if not phrase_check.passed:
            return (
                {
                    "status": "error",
                    "command": "build",
                    "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
                    "error_type": "safety",
                    "error": "Phrase table failed FR-43 safety validation.",
                    "violations": list(phrase_check.errors),
                },
                EXIT_SAFETY_FAILED,
            )

    strict_suppress = bool(getattr(args, "strict_suppress", False))
    if is_fallback:
        feat_res = compute_features(qual_res.active_tables, as_of_date, survey_identified=False)
        score_result = None
        fairness_report = None
        aggregates = compute_aggregates(
            qual_res.active_tables,
            feat_res,
            qual_res,
            as_of=as_of_date,
            horizon_days=gate_state.horizon_days,
            annual_rate=None,
            score_result=None,
            fallback_mode=True,
            suppress_aggregates=strict_suppress,
        )
    else:
        feat_res = compute_features(
            qual_res.active_tables,
            as_of_date,
            survey_identified=gate_state.survey_variant_active,
        )
        score_result = score_production_cohort(
            feat_res,
            gate_state,
            annual_rate=annual_rate,
            identifiers_by_id=loaded.identifiers_by_id,
            active_tables=qual_res.active_tables,
        )
        band_by_emp_id = {rec["employee_id"]: rec["band"] for rec in score_result.employee_records}
        fairness_report = run_fairness_audit(
            qual_res.active_audit_tables,
            qual_res.active_employee_ids,
            band_by_emp_id,
            as_of=as_of_date,
            k=5,
            suppress_small_groups=strict_suppress,
        )
        aggregates = compute_aggregates(
            qual_res.active_tables,
            feat_res,
            qual_res,
            as_of=as_of_date,
            horizon_days=score_result.horizon_days,
            annual_rate=annual_rate,
            score_result=score_result,
            fallback_mode=False,
            suppress_aggregates=strict_suppress,
        )

    safe_summary = build_safe_summary(
        inspect_report=inspect_report,
        quality_result=qual_res,
        aggregates=aggregates,
        fairness_report=fairness_report,
        gate_state=gate_state,
        as_of=as_of_date,
        annual_rate=None if is_fallback else annual_rate,
        excluded_objector_count=loaded.excluded_objector_count,
    )
    safe_summary_bytes = canonical_json_bytes(safe_summary)
    safe_summary_sha256 = hashlib.sha256(safe_summary_bytes).hexdigest()

    driver_titles = {
        str(k): str(v.get("title") or k)
        for k, v in (phrases_cfg.get("drivers") or {}).items()
        if isinstance(v, dict)
    }

    tie_info: dict[str, Any] = {}
    if is_fallback:
        org_html = render_fallback_dashboard(safe_summary, build_time=build_time_utc)
    else:
        assert score_result is not None
        tie_info = {
            "ties_placed_lower_high": score_result.band_assignment.ties_placed_lower_high,
            "ties_placed_lower_medium": score_result.band_assignment.ties_placed_lower_medium,
            "top_tie_banner": score_result.band_assignment.top_tie_banner,
        }
        org_html = render_org_dashboard(
            safe_summary,
            replacement_cost=aggregates.get("replacement_cost"),
            band_tie_info=tie_info,
            build_time=build_time_utc,
            driver_titles=driver_titles,
            operational_metrics=aggregates.get("operational_metrics"),
        )

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    forbidden_idents: set[str] = set()
    for eid, ename in loaded.identifiers_by_id.items():
        if eid:
            forbidden_idents.add(str(eid))
        if ename:
            forbidden_idents.add(str(ename))
    for ex_id in exclude_ids or ():
        if ex_id:
            forbidden_idents.add(str(ex_id))
    for rows in loaded.tables.values():
        for row in rows:
            eid_val = row.get("employee_id")
            if eid_val:
                forbidden_idents.add(str(eid_val))

    staged: list[tuple[Path, Path]] = []
    org_html_path = out_dir / "org-dashboard.html"
    safe_summary_path = out_dir / "safe_summary.json"
    build_meta_path = out_dir / "build-meta.json"
    hr_html_path = out_dir / "hr-local-dashboard.html"
    hr_payload_path = out_dir / "hr-payload.canonical.json"

    try:
        tmp_org = _write_staged_text(out_dir, ".org-dashboard-", ".html.tmp", org_html)
        staged.append((tmp_org, org_html_path))

        audited_text = tmp_org.read_text(encoding="utf-8")
        audit_res = audit_org_html(
            audited_text,
            as_of=as_of_date,
            forbidden_identifiers=sorted(forbidden_idents),
            fallback_mode=is_fallback,
        )
        if not audit_res.passed:
            _cleanup_staged(staged)
            return (
                {
                    "status": "error",
                    "command": "build",
                    "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
                    "error_type": "safety",
                    "error": "Post-build HTML audit failed; no output files written.",
                    "violations": list(audit_res.violations),
                },
                EXIT_SAFETY_FAILED,
            )

        org_html_sha256 = hashlib.sha256(audited_text.encode("utf-8")).hexdigest()

        hr_file_generated = False
        hr_file_skipped_reason: str | None = None
        hr_payload_sha256: str | None = None
        hr_html_sha256: str | None = None
        notices = list(gate_state.notices)

        if args.hr_file:
            if is_fallback:
                hr_file_skipped_reason = (
                    "Holdout model failed; HR-only individual output is refused in fallback mode (FR-31)."
                )
                notices.append(hr_file_skipped_reason)
            else:
                assert score_result is not None
                hr_payload = build_hr_payload(
                    score_result=score_result,
                    aggregates=aggregates,
                    fairness_report=fairness_report,
                    phrases_config=phrases_cfg,
                    as_of=as_of_date,
                    purpose=str(args.purpose).strip(),
                    gate_state=gate_state,
                )
                hr_payload_bytes = canonical_json_bytes(hr_payload)
                hr_payload_sha256 = hashlib.sha256(hr_payload_bytes).hexdigest()
                hr_html = render_hr_dashboard(
                    hr_payload,
                    band_tie_info=tie_info,
                    build_time=build_time_utc,
                )
                raw_names = [str(n) for n in loaded.identifiers_by_id.values() if n]
                hr_audit = audit_hr_html(hr_html, raw_names=raw_names, as_of=as_of_date)
                if not hr_audit.passed:
                    _cleanup_staged(staged)
                    return (
                        {
                            "status": "error",
                            "command": "build",
                            "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
                            "error_type": "safety",
                            "error": "Post-build HR HTML audit failed (D34 masking / CSP); no output files written.",
                            "violations": list(hr_audit.violations),
                        },
                        EXIT_SAFETY_FAILED,
                    )
                hr_html_bytes = hr_html.encode("utf-8")
                hr_html_sha256 = hashlib.sha256(hr_html_bytes).hexdigest()
                tmp_hr_payload = _write_staged_bytes(
                    out_dir, ".hr-payload-", ".json.tmp", hr_payload_bytes, mode=0o600
                )
                tmp_hr_html = _write_staged_bytes(
                    out_dir, ".hr-dashboard-", ".html.tmp", hr_html_bytes, mode=0o600
                )
                staged.append((tmp_hr_payload, hr_payload_path))
                staged.append((tmp_hr_html, hr_html_path))
                hr_file_generated = True

        build_meta = {
            "as_of_date": as_of_date.isoformat(),
            "mode": gate_state.mode,
            "fallback_mode": is_fallback,
            "model_version": gate_state.model_version,
            "model_family": (gate_state.active_spec or {}).get("family"),
            "model_status": gate_state.holdout_status,
            "model_sha256": gate_state.model_sha256,
            "input_sha256": input_sha256,
            "safe_summary_sha256": safe_summary_sha256,
            "org_html_sha256": org_html_sha256,
            "excluded_objector_count": loaded.excluded_objector_count,
        }
        tmp_summary = _write_staged_bytes(
            out_dir, ".safe-summary-", ".json.tmp", safe_summary_bytes + b"\n"
        )
        tmp_meta = _write_staged_text(
            out_dir,
            ".build-meta-",
            ".json.tmp",
            json.dumps(build_meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
        staged.append((tmp_summary, safe_summary_path))
        staged.append((tmp_meta, build_meta_path))

        for tmp_path, final_path in staged:
            os.replace(tmp_path, final_path)
        staged.clear()
    except Exception:
        _cleanup_staged(staged)
        raise

    elapsed_s = max(0.0, time.monotonic() - started)
    limits_path = Path(args.limits) if args.limits else (_CONFIG_DIR / "limits.json")
    limit_warnings = _check_runtime_limits(
        limits_path, "build", elapsed_s, explicit=bool(args.limits)
    )

    build_hashes = {
        "safe_summary": safe_summary_sha256,
        "org_html": org_html_sha256,
    }
    append_audit_entry(
        state_dir=args.state_dir,
        action="build",
        utc_time=build_time_utc,
        os_user=os_user,
        purpose=str(args.purpose).strip() if args.purpose else "organization analysis",
        input_hash=input_sha256,
        as_of_date=as_of_date.isoformat(),
        model_version=gate_state.model_version,
        model_status=gate_state.holdout_status,
        output_hashes=build_hashes,
        excluded_objector_count=loaded.excluded_objector_count,
        limit_warnings=limit_warnings,
    )
    if hr_file_generated and hr_html_sha256 and hr_payload_sha256:
        append_audit_entry(
            state_dir=args.state_dir,
            action="hr-file",
            utc_time=build_time_utc,
            os_user=os_user,
            purpose=str(args.purpose).strip(),
            input_hash=input_sha256,
            as_of_date=as_of_date.isoformat(),
            model_version=gate_state.model_version,
            model_status=gate_state.holdout_status,
            output_hashes={
                "hr_html": hr_html_sha256,
                "hr_payload": hr_payload_sha256,
            },
            excluded_objector_count=loaded.excluded_objector_count,
            limit_warnings=limit_warnings,
        )

    canonical_hashes: dict[str, str] = {"safe_summary": safe_summary_sha256}
    if hr_payload_sha256 is not None:
        canonical_hashes["hr_payload"] = hr_payload_sha256

    return (
        {
            "status": "ok",
            "command": "build",
            "elapsed_ms": round(elapsed_s * 1000.0, 3),
            "mode": gate_state.mode,
            "fallback_mode": is_fallback,
            "as_of_date": as_of_date.isoformat(),
            "model_version": gate_state.model_version,
            "model_status": gate_state.holdout_status,
            "survey_variant_active": gate_state.survey_variant_active,
            "counts": {
                "total_employees": int(qual_res.report["total_employees"]),
                "active_employees": int(qual_res.report["active_employees"]),
                "on_leave_count": int(qual_res.on_leave_count),
                "excluded_objector_count": int(loaded.excluded_objector_count),
            },
            "paths": {
                "out_dir": str(out_dir),
                "safe_summary": str(safe_summary_path),
                "org_html": str(org_html_path),
                "build_meta": str(build_meta_path),
                "hr_html": str(hr_html_path) if hr_file_generated else None,
                "hr_payload": str(hr_payload_path) if hr_file_generated else None,
            },
            "canonical_sha256": canonical_hashes,
            "org_html_sha256": org_html_sha256,
            "input_sha256": input_sha256,
            "hr_file_generated": hr_file_generated,
            "hr_file_skipped_reason": hr_file_skipped_reason,
            "notices": notices,
            "limit_warnings": limit_warnings,
        },
        EXIT_OK,
    )


def _run_render_org(args: argparse.Namespace, started: float) -> tuple[dict[str, Any], int]:
    org_html_path = Path(args.org_html)
    summary_path = Path(args.safe_summary)
    narrative_path = Path(args.narrative)
    forbidden_path = Path(args.forbidden)

    for label, p in (
        ("org-html", org_html_path),
        ("safe-summary", summary_path),
        ("narrative", narrative_path),
        ("forbidden-phrases", forbidden_path),
    ):
        if not p.is_file():
            raise FileNotFoundError(f"{label} file not found: {p}")

    safe_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if not isinstance(safe_summary, dict):
        raise _CliInputError("safe_summary.json must be a JSON object.")
    narrative_text = narrative_path.read_text(encoding="utf-8")
    org_html_text = org_html_path.read_text(encoding="utf-8")

    nar_res = validate_org_narrative(narrative_text, safe_summary, forbidden_path)
    if not nar_res.passed:
        return (
            {
                "status": "error",
                "command": "render-org",
                "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
                "error_type": "safety",
                "error": "Organization narrative failed FR-43 safety validation.",
                "errors": list(nar_res.errors),
                "unmatched_numbers": list(nar_res.unmatched_numbers),
                "forbidden_matches": list(nar_res.forbidden_matches),
            },
            EXIT_SAFETY_FAILED,
        )

    try:
        updated_html = render_org_with_narrative(org_html_text, narrative_text)
    except ValueError as exc:
        raise _CliInputError(str(exc)) from exc

    as_of_val: datetime.date | None = None
    if args.as_of:
        as_of_val = _parse_iso_date(args.as_of, "--as-of")
    elif isinstance(safe_summary.get("as_of_date"), str):
        as_of_val = _parse_iso_date(safe_summary["as_of_date"], "safe_summary.as_of_date")

    is_fallback = str(safe_summary.get("mode") or "") == "fallback"
    target_path = Path(args.out) if args.out else org_html_path
    target_path.parent.mkdir(parents=True, exist_ok=True)

    tmp_path = _write_staged_text(target_path.parent, ".render-org-", ".html.tmp", updated_html)
    try:
        tmp_text = tmp_path.read_text(encoding="utf-8")
        audit_res = audit_org_html(
            tmp_text,
            as_of=as_of_val,
            fallback_mode=is_fallback,
        )
        if not audit_res.passed:
            tmp_path.unlink(missing_ok=True)
            return (
                {
                    "status": "error",
                    "command": "render-org",
                    "elapsed_ms": round((time.monotonic() - started) * 1000.0, 3),
                    "error_type": "safety",
                    "error": "Rendered organization HTML failed post-build audit; target untouched.",
                    "violations": list(audit_res.violations),
                },
                EXIT_SAFETY_FAILED,
            )
        final_sha256 = hashlib.sha256(tmp_text.encode("utf-8")).hexdigest()
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    elapsed_s = max(0.0, time.monotonic() - started)
    limits_path = Path(args.limits) if args.limits else (_CONFIG_DIR / "limits.json")
    limit_warnings = _check_runtime_limits(
        limits_path, "render-org", elapsed_s, explicit=bool(args.limits)
    )

    input_hash: str | None = None
    excluded_count = int(safe_summary.get("excluded_objector_count") or 0)
    meta_path = org_html_path.parent / "build-meta.json"
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                input_hash = meta.get("input_sha256")
        except (OSError, json.JSONDecodeError):
            pass

    append_audit_entry(
        state_dir=args.state_dir,
        action="render-org",
        utc_time=_utc_now_iso(),
        os_user=_safe_os_user(),
        purpose="organization dashboard narrative",
        input_hash=input_hash,
        as_of_date=as_of_val.isoformat() if as_of_val else None,
        model_version=str(safe_summary.get("model_version") or ""),
        model_status=str(safe_summary.get("holdout_status") or ""),
        output_hashes={
            "org_html": final_sha256,
            "safe_summary": _sha256_file(summary_path),
        },
        excluded_objector_count=excluded_count,
        limit_warnings=limit_warnings,
    )

    return (
        {
            "status": "ok",
            "command": "render-org",
            "elapsed_ms": round(elapsed_s * 1000.0, 3),
            "org_html": str(target_path),
            "org_html_sha256": final_sha256,
            "narrative_check": {
                "passed": True,
                "extracted_number_count": len(nar_res.extracted_numbers),
            },
            "audit": {"passed": True, "violation_count": 0},
            "limit_warnings": limit_warnings,
        },
        EXIT_OK,
    )


def _run_audit_html(args: argparse.Namespace, started: float) -> tuple[dict[str, Any], int]:
    html_path = Path(args.html_path)
    if not html_path.is_file():
        raise FileNotFoundError(f"HTML file not found: {html_path}")

    as_of_val: datetime.date | None = None
    if args.as_of:
        as_of_val = _parse_iso_date(args.as_of, "--as-of")

    html_text = html_path.read_text(encoding="utf-8")
    res = audit_org_html(
        html_text,
        as_of=as_of_val,
        fallback_mode=True if args.fallback else None,
    )
    elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
    code = EXIT_OK if res.passed else EXIT_SAFETY_FAILED
    return (
        {
            "status": "ok" if res.passed else "error",
            "command": "audit-html",
            "elapsed_ms": elapsed_ms,
            "file": str(html_path),
            "passed": res.passed,
            "violation_count": len(res.violations),
            "violations": list(res.violations),
        },
        code,
    )


def main(argv: list[str] | None = None) -> int:
    started = time.monotonic()
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except _CliInputError as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return _emit_json(
            {
                "status": "error",
                "elapsed_ms": elapsed_ms,
                "error_type": "input",
                "error": str(exc),
            },
            EXIT_INPUT_ERROR,
        )
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_INPUT_ERROR
        return code if code == 0 else EXIT_INPUT_ERROR

    cmd = args.command
    try:
        if cmd == "inspect":
            report = inspect_workbook(args.xlsx)
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
            return _emit_json(
                {
                    "status": "ok",
                    "command": "inspect",
                    "elapsed_ms": elapsed_ms,
                    **report,
                },
                EXIT_OK,
            )

        if cmd == "map":
            report = inspect_workbook(args.xlsx)
            user_map = Path(args.mapping) if args.mapping else None
            if user_map is not None and not user_map.is_file():
                raise MappingError(f"User mapping file not found: {user_map}")
            mapping_res = resolve_mapping(
                report,
                aliases_path=Path(args.aliases),
                fixture_mapping_path=Path(args.fixture_mapping),
                user_mapping_path=user_map,
            )
            template_written: str | None = None
            if args.out_template:
                out_path = Path(args.out_template)
                write_mapping_template(mapping_res["unmapped"], out_path)
                template_written = str(out_path)
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
            payload: dict[str, Any] = {
                "status": "ok",
                "command": "map",
                "elapsed_ms": elapsed_ms,
                "file": report["file"],
                "hidden_sheets": report["hidden_sheets"],
                "total_comments": report["total_comments"],
                **mapping_res,
            }
            if template_written is not None:
                payload["template_path"] = template_written
            return _emit_json(payload, EXIT_OK)

        if cmd == "verify-vendor":
            vdir = Path(args.vendor_dir) if args.vendor_dir else None
            res = verify_vendor(vdir)
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
            status = "ok" if res["ok"] else "error"
            code = EXIT_OK if res["ok"] else EXIT_SAFETY_FAILED
            return _emit_json(
                {
                    "status": status,
                    "command": "verify-vendor",
                    "elapsed_ms": elapsed_ms,
                    **res,
                },
                code,
            )

        if cmd == "build":
            payload, code = _run_build(args, started)
            return _emit_json(payload, code)

        if cmd == "render-org":
            payload, code = _run_render_org(args, started)
            return _emit_json(payload, code)

        if cmd == "audit-html":
            payload, code = _run_audit_html(args, started)
            return _emit_json(payload, code)

    except (XlsxSecurityError, AsOfAssertionError, ModelVerificationError, AuditLogError) as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return _emit_json(
            {
                "status": "error",
                "command": cmd,
                "elapsed_ms": elapsed_ms,
                "error_type": "safety",
                "error": str(exc),
            },
            EXIT_SAFETY_FAILED,
        )
    except (
        _CliInputError,
        FileNotFoundError,
        PermissionError,
        IsADirectoryError,
        XlsxFormatError,
        MappingError,
        LoadError,
        AsOfMismatchError,
        ModelDevModeRequiredError,
        json.JSONDecodeError,
    ) as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return _emit_json(
            {
                "status": "error",
                "command": cmd,
                "elapsed_ms": elapsed_ms,
                "error_type": "input",
                "error": str(exc),
            },
            EXIT_INPUT_ERROR,
        )
    except Exception as exc:  # pragma: no cover
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return _emit_json(
            {
                "status": "error",
                "command": cmd,
                "elapsed_ms": elapsed_ms,
                "error_type": "unexpected",
                "error": f"{type(exc).__name__}: {exc}",
            },
            EXIT_UNEXPECTED,
        )

    return EXIT_UNEXPECTED


if __name__ == "__main__":
    raise SystemExit(main())
