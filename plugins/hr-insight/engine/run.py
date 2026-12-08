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
import hashlib
import json
import re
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

from hr_insight.mapping import (  # noqa: E402
    MappingError,
    resolve_mapping,
    write_mapping_template,
)
from hr_insight.xlsx import (  # noqa: E402
    XlsxFormatError,
    XlsxSecurityError,
    inspect_workbook,
)

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_INPUT_ERROR = 2
EXIT_RUNTIME_TOO_OLD = 3
EXIT_SAFETY_FAILED = 4

_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+)$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="HR Insight deterministic engine CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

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

    # Clean placeholders for later pipeline phases
    p_build = sub.add_parser("build", help="Run full analysis pipeline (later step)")
    p_build.add_argument("args", nargs=argparse.REMAINDER)

    p_render = sub.add_parser("render-org", help="Render organization HTML (later step)")
    p_render.add_argument("args", nargs=argparse.REMAINDER)

    p_audit = sub.add_parser("audit-html", help="Audit generated HTML (later step)")
    p_audit.add_argument("args", nargs=argparse.REMAINDER)

    return parser


def main(argv: list[str] | None = None) -> int:
    started = time.monotonic()
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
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

        if cmd in ("build", "render-org", "audit-html"):
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
            return _emit_json(
                {
                    "status": "error",
                    "command": cmd,
                    "elapsed_ms": elapsed_ms,
                    "error": f"Subcommand {cmd!r} is not implemented yet",
                },
                EXIT_UNEXPECTED,
            )

    except XlsxSecurityError as exc:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        return _emit_json(
            {
                "status": "error",
                "command": cmd,
                "elapsed_ms": elapsed_ms,
                "error_type": "security",
                "error": str(exc),
            },
            EXIT_SAFETY_FAILED,
        )
    except (FileNotFoundError, PermissionError, IsADirectoryError, XlsxFormatError, MappingError) as exc:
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
