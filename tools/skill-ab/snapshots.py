"""Freeze a plugin folder as a hash-named copy (skill-ab D-02).

A snapshot lives at <workspace>/<plugin name>/_snapshots/<version>_<hash8>/:

    plugin/          the copy that eval runs load (via a neutral arm copy)
    snapshot.json    version, full hash, git HEAD, uncommitted flag, time, source

The hash covers sorted relative paths and file contents, skipping bytecode,
.DS_Store, and eval results, so the same content always maps to the same
snapshot and is stored once.
"""

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

MANIFEST: Final = Path(".claude-plugin") / "plugin.json"
SNAPSHOTS_DIR: Final = "_snapshots"
COPY_DIR: Final = "plugin"
META_FILE: Final = "snapshot.json"
_SKIP_NAMES: Final = frozenset({"__pycache__", ".DS_Store", ".git"})


class SnapshotError(Exception):
    """A plugin folder or snapshot cannot be used."""


@dataclass(frozen=True)
class Snapshot:
    id: str
    path: Path  # the snapshot folder; the plugin copy is path / COPY_DIR
    version: str
    content_hash: str

    @property
    def plugin_dir(self) -> Path:
        return self.path / COPY_DIR


def _skipped(rel: Path) -> bool:
    if any(part in _SKIP_NAMES for part in rel.parts):
        return True
    # Results that `claude plugin eval` writes by default: evals/**/results/
    return "evals" in rel.parts and "results" in rel.parts[rel.parts.index("evals") + 1 :]


def files_of(root: Path) -> list[Path]:
    """Relative paths of the files a snapshot covers, sorted."""
    return sorted(
        p.relative_to(root) for p in root.rglob("*") if p.is_file() and not _skipped(p.relative_to(root))
    )


def content_hash(root: Path) -> str:
    """SHA-256 over every covered file's relative path and bytes."""
    digest = hashlib.sha256()
    for rel in files_of(root):
        data = (root / rel).read_bytes()
        digest.update(rel.as_posix().encode("utf-8") + b"\0" + str(len(data)).encode() + b"\0" + data)
    return digest.hexdigest()


def read_manifest(plugin_dir: Path) -> dict:
    path = plugin_dir / MANIFEST
    if not path.is_file():
        raise SnapshotError(f"Not a plugin folder (no {MANIFEST}): {plugin_dir}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not manifest.get("name") or not manifest.get("version"):
        raise SnapshotError(f"{path} needs a name and a version")
    return manifest


def ensure_outside_plugins(path: Path) -> None:
    """Refuse a location inside any plugin folder: installs copy the whole folder."""
    for folder in (path.resolve(), *path.resolve().parents):
        if (folder / MANIFEST).is_file():
            raise SnapshotError(f"{path} is inside the plugin folder {folder}")


def _git(plugin_dir: Path, *args: str) -> str | None:
    done = subprocess.run(["git", "-C", str(plugin_dir), *args], capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else None


def take(plugin_dir: Path, workspace: Path) -> Snapshot:
    """Snapshot plugin_dir under workspace, or return the existing snapshot of the same content."""
    plugin_dir = plugin_dir.resolve()
    manifest = read_manifest(plugin_dir)
    ensure_outside_plugins(workspace)
    full = content_hash(plugin_dir)
    snapshot_id = f"{manifest['version']}_{full[:8]}"
    folder = workspace / manifest["name"] / SNAPSHOTS_DIR / snapshot_id
    if folder.exists():
        return load(folder)
    staging = folder.with_name(f".{snapshot_id}.partial")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for rel in files_of(plugin_dir):
        (staging / COPY_DIR / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(plugin_dir / rel, staging / COPY_DIR / rel)
    status = _git(plugin_dir, "status", "--porcelain", "--", ".")
    meta = {
        "id": snapshot_id,
        "plugin": manifest["name"],
        "version": manifest["version"],
        "content_hash": full,
        "git_head": _git(plugin_dir, "rev-parse", "HEAD"),
        "uncommitted_changes": None if status is None else bool(status),
        "taken_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(plugin_dir),
    }
    (staging / META_FILE).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    staging.rename(folder)
    return load(folder)


def load(folder: Path) -> Snapshot:
    """Load a snapshot and check that its copy still has the recorded content."""
    meta_path = folder / META_FILE
    if not meta_path.is_file():
        raise SnapshotError(f"Not a snapshot (no {META_FILE}): {folder}")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    actual = content_hash(folder / COPY_DIR)
    if actual != meta["content_hash"]:
        raise SnapshotError(f"Snapshot {meta['id']} was changed after it was taken; take a new one")
    return Snapshot(meta["id"], folder, meta["version"], meta["content_hash"])


def resolve(ref: str, plugin_name: str, workspace: Path) -> Snapshot:
    """A snapshot id under the workspace, or a plugin folder to snapshot now."""
    snapshots_dir = workspace / plugin_name / SNAPSHOTS_DIR
    # An id is a bare folder name; anything with a separator is a path.
    if "/" not in ref and (snapshots_dir / ref).is_dir():
        return load(snapshots_dir / ref)
    path = Path(ref)
    if path.is_dir():
        return take(path, workspace)
    raise SnapshotError(f"No snapshot {ref!r} under {snapshots_dir} and no plugin folder at {ref}")
