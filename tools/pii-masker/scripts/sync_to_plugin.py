#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import shutil
import sys


REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE = REPO_ROOT / "tools" / "pii-masker" / "pii_masker"
DEFAULT_VENDOR = REPO_ROOT / "plugins" / "hr-insight" / "engine" / "vendor"
MANIFEST_NAME = "VENDOR.sha256"
IGNORED_DIRS = {"__pycache__"}
IGNORED_SUFFIXES = (".pyc", ".pyo")
IGNORED_FILES = {".DS_Store"}


def _is_ignored(rel: Path) -> bool:
    if any(part in IGNORED_DIRS for part in rel.parts):
        return True
    if rel.name in IGNORED_FILES:
        return True
    return rel.name.endswith(IGNORED_SUFFIXES)


def _hash_package_tree(pkg_dir: Path) -> dict[str, str]:
    if not pkg_dir.is_dir():
        return {}
    digests: dict[str, str] = {}
    for path in sorted(pkg_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(pkg_dir)
        if _is_ignored(rel):
            continue
        manifest_rel = (Path("pii_masker") / rel).as_posix()
        digests[manifest_rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def _parse_manifest(manifest_path: Path) -> dict[str, str]:
    content = manifest_path.read_text(encoding="utf-8")
    parsed: dict[str, str] = {}
    for lineno, line in enumerate(content.splitlines(), start=1):
        if not line.strip():
            continue
        parts = line.split("  ", maxsplit=1)
        if len(parts) != 2:
            raise ValueError(f"Malformed manifest line {lineno}: {line!r}")
        digest, rel = parts
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"Invalid SHA-256 digest on line {lineno}: {digest!r}")
        if rel in parsed:
            raise ValueError(f"Duplicate manifest entry on line {lineno}: {rel!r}")
        parsed[rel] = digest
    return parsed


def sync_package(source_pkg: Path, vendor_dir: Path) -> int:
    """Cleanly copy source_pkg into vendor_dir/pii_masker and write VENDOR.sha256."""
    if not source_pkg.is_dir():
        print(f"ERROR: source directory not found: {source_pkg}", file=sys.stderr)
        return 1

    target_pkg = vendor_dir / "pii_masker"
    vendor_dir.mkdir(parents=True, exist_ok=True)
    if target_pkg.exists():
        shutil.rmtree(target_pkg)

    def _ignore_filter(_dir: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for name in names:
            if name in IGNORED_DIRS or name in IGNORED_FILES or name.endswith(IGNORED_SUFFIXES):
                ignored.add(name)
        return ignored

    shutil.copytree(source_pkg, target_pkg, ignore=_ignore_filter)

    digests = _hash_package_tree(target_pkg)
    manifest_lines = [f"{digests[rel]}  {rel}" for rel in sorted(digests)]
    manifest_path = vendor_dir / MANIFEST_NAME
    manifest_path.write_text("\n".join(manifest_lines) + "\n", encoding="utf-8")
    print(f"Synced {len(digests)} files to {target_pkg} and wrote {manifest_path}")
    return 0


def verify_package(source_pkg: Path, vendor_dir: Path) -> int:
    """Verify exact SHA-256 parity across source_pkg, vendor_dir/pii_masker, and VENDOR.sha256."""
    target_pkg = vendor_dir / "pii_masker"
    manifest_path = vendor_dir / MANIFEST_NAME

    if not source_pkg.is_dir():
        print(f"VERIFY FAILED: source directory missing: {source_pkg}", file=sys.stderr)
        return 1
    if not target_pkg.is_dir():
        print(f"VERIFY FAILED: vendored directory missing: {target_pkg}", file=sys.stderr)
        return 1
    if not manifest_path.is_file():
        print(f"VERIFY FAILED: manifest missing: {manifest_path}", file=sys.stderr)
        return 1

    try:
        manifest_hashes = _parse_manifest(manifest_path)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"VERIFY FAILED: invalid manifest {manifest_path}: {exc}", file=sys.stderr)
        return 1

    source_hashes = _hash_package_tree(source_pkg)
    vendor_hashes = _hash_package_tree(target_pkg)

    errors: list[str] = []
    if source_hashes != manifest_hashes:
        missing_in_manifest = sorted(set(source_hashes) - set(manifest_hashes))
        extra_in_manifest = sorted(set(manifest_hashes) - set(source_hashes))
        changed = sorted(
            rel
            for rel in set(source_hashes) & set(manifest_hashes)
            if source_hashes[rel] != manifest_hashes[rel]
        )
        errors.append(
            f"source vs manifest drift (missing={missing_in_manifest}, "
            f"extra={extra_in_manifest}, changed={changed})"
        )

    if vendor_hashes != manifest_hashes:
        missing_in_vendor = sorted(set(manifest_hashes) - set(vendor_hashes))
        extra_in_vendor = sorted(set(vendor_hashes) - set(manifest_hashes))
        changed = sorted(
            rel
            for rel in set(vendor_hashes) & set(manifest_hashes)
            if vendor_hashes[rel] != manifest_hashes[rel]
        )
        errors.append(
            f"vendor vs manifest drift (missing={missing_in_vendor}, "
            f"extra={extra_in_vendor}, changed={changed})"
        )

    if errors:
        print("VERIFY FAILED: " + "; ".join(errors), file=sys.stderr)
        return 1

    print(f"VERIFY OK: {len(manifest_hashes)} files match source and {manifest_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Sync tools/pii-masker/pii_masker into plugins/hr-insight/engine/vendor/."
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify source, vendored copy, and VENDOR.sha256 parity without modifying files.",
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--vendor", type=Path, default=DEFAULT_VENDOR)
    args = parser.parse_args(argv)

    if args.verify:
        return verify_package(args.source, args.vendor)
    return sync_package(args.source, args.vendor)


if __name__ == "__main__":
    raise SystemExit(main())
