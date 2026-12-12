"""Layer 1: run a plugin's scripts on fixed inputs and compare their output (skill-ab D-04).

Only `result/` folders are read; a path with a `private` segment is refused, so
names and the pseudonym map never reach a diff (R-10). Before comparison every
pseudonym (P-<digits>) becomes P-*, and every version tag (_v<x.y.z>, -r<N>)
becomes _v*, in file names and in contents. A difference is reported by file,
place (sheet, key path, or line count), and count, never by value.
"""

import difflib
import glob
import json
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_PSEUDONYM: Final = re.compile(r"\bP-\d+\b")
_VERSION_TAG: Final = re.compile(r"_v\d+\.\d+\.\d+(?:-r\d+)?")
_NS: Final = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


class CompareError(Exception):
    """Layer 1 cannot run or compare."""


@dataclass(frozen=True)
class Difference:
    file: str
    place: str
    count: int

    def line(self) -> str:
        return f"{self.file} | {self.place} | {self.count}"


def mask(text: str) -> str:
    return _VERSION_TAG.sub("_v*", _PSEUDONYM.sub("P-*", text))


def _mask_value(value: object) -> object:
    if isinstance(value, dict):
        return {mask(k): _mask_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_value(v) for v in value]
    return mask(value) if isinstance(value, str) else value


def _guard(path: Path, base: Path) -> Path:
    """Refuse a path with a `private` segment below base (base itself may sit anywhere, e.g. /private/tmp)."""
    if "private" in path.relative_to(base).parts:
        raise CompareError(f"Refusing to read a private path: {path.relative_to(base)}")
    return path


# --- reading -----------------------------------------------------------------


def read_xlsx(path: Path) -> dict[str, list[list[str]]]:
    """Every sheet of an .xlsx file as rows of cell text, in workbook order."""
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")) for si in root.findall("m:si", _NS)]
        rels = {
            r.get("Id"): r.get("Target")
            for r in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels")).findall("rel:Relationship", _NS)
        }
        sheets: dict[str, list[list[str]]] = {}
        for sheet in ET.fromstring(archive.read("xl/workbook.xml")).find("m:sheets", _NS):
            target = rels[sheet.get(f"{{{_NS['r']}}}id")].lstrip("/")
            part = target if target.startswith("xl/") else f"xl/{target}"
            sheets[sheet.get("name")] = _rows(ET.fromstring(archive.read(part)), shared)
        return sheets


def _rows(root: ET.Element, shared: list[str]) -> list[list[str]]:
    rows = []
    for row in root.iter(f"{{{_NS['m']}}}row"):
        cells: dict[int, str] = {}
        for c in row.findall("m:c", _NS):
            column = _column(c.get("r", ""))
            v, inline = c.find("m:v", _NS), c.find("m:is", _NS)
            if c.get("t") == "s" and v is not None:
                cells[column] = shared[int(v.text)]
            elif inline is not None:
                cells[column] = "".join(t.text or "" for t in inline.iter(f"{{{_NS['m']}}}t"))
            else:
                cells[column] = v.text if v is not None and v.text is not None else ""
        rows.append([cells.get(i, "") for i in range(max(cells, default=-1) + 1)])
    return rows


def _column(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref)
    index = 0
    for ch in letters.group() if letters else "A":
        index = index * 26 + ord(ch) - 64
    return index - 1


# --- comparing ---------------------------------------------------------------


def _json_paths(a: object, b: object, path: str = "$") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                out.append(f"{path}.{key}")
            else:
                out.extend(_json_paths(a[key], b[key], f"{path}.{key}"))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}[len]"]
        return [p for i, (x, y) in enumerate(zip(a, b, strict=True)) for p in _json_paths(x, y, f"{path}[{i}]")]
    return [] if a == b else [path]


def compare_files(a: Path, b: Path, label: str) -> list[Difference]:
    """Compare two files of the same kind; callers pass only paths from result_files."""
    suffix = a.suffix.lower()
    if suffix == ".json":
        left = _mask_value(json.loads(a.read_text(encoding="utf-8")))
        right = _mask_value(json.loads(b.read_text(encoding="utf-8")))
        paths = _json_paths(left, right)
        return [Difference(label, p, 1) for p in paths]
    if suffix == ".xlsx":
        left = {mask(k): [[mask(c) for c in r] for r in v] for k, v in read_xlsx(a).items()}
        right = {mask(k): [[mask(c) for c in r] for r in v] for k, v in read_xlsx(b).items()}
        out = [Difference(label, f"sheet {name} only on one side", 1) for name in sorted(set(left) ^ set(right))]
        for name in [n for n in left if n in right]:
            rows = sum(1 for x, y in zip(left[name], right[name], strict=False) if x != y)
            rows += abs(len(left[name]) - len(right[name]))
            if rows:
                out.append(Difference(label, f"sheet {name}: rows", rows))
        return out
    left_text = mask(a.read_text(encoding="utf-8", errors="replace")).splitlines()
    right_text = mask(b.read_text(encoding="utf-8", errors="replace")).splitlines()
    if left_text == right_text:
        return []
    changed = sum(1 for line in difflib.unified_diff(left_text, right_text, lineterm="", n=0)
                  if line[:1] in "+-" and line[:3] not in ("+++", "---"))  # fmt: skip
    return [Difference(label, "lines", changed)]


def result_files(out_root: Path) -> dict[str, Path]:
    """Masked relative name -> path for every file under */result/ of an output root."""
    files = {}
    for path in sorted(out_root.glob("*/result/*")):
        if path.is_file():
            files[mask(str(path.relative_to(out_root)))] = _guard(path, out_root)
    return files


def compare_outputs(a_root: Path, b_root: Path) -> list[Difference]:
    left, right = result_files(a_root), result_files(b_root)
    out = [Difference(name, "file on one side only", 1) for name in sorted(set(left) ^ set(right))]
    for name in sorted(set(left) & set(right)):
        out.extend(compare_files(left[name], right[name], name))
    return out


# --- running -----------------------------------------------------------------


def load_target(path: Path) -> dict:
    target = json.loads(path.read_text(encoding="utf-8"))
    if not target.get("steps"):
        raise CompareError(f"{path}: no steps")
    return target


def run_steps(target: dict, plugin_dir: Path, out_root: Path) -> None:
    """Run the target's script steps from one plugin copy into out_root."""
    out_root.mkdir(parents=True)
    for number, step in enumerate(target["steps"], start=1):
        runs = [p for p in out_root.iterdir() if p.is_dir()]
        values = {"plugin": str(plugin_dir), "out": str(out_root), "run": str(runs[0]) if len(runs) == 1 else ""}
        argv = []
        for arg in step:
            arg = arg.format(**values)
            if "*" in arg:
                matches = glob.glob(arg)
                if len(matches) != 1:
                    raise CompareError(f"step {number}: {mask(arg)} matched {len(matches)} files")
                arg = matches[0]
            argv.append(arg)
        done = subprocess.run(argv, capture_output=True, text=True, check=False, cwd=out_root)
        if done.returncode != 0:
            _drop_private(out_root)
            raise CompareError(f"step {number} exited {done.returncode}: {mask(done.stderr.strip())[-500:]}")
    _drop_private(out_root)


def _drop_private(out_root: Path) -> None:
    """Layer 1 compares result/ only; the scripts' private/ folders (pseudonym maps) are not kept."""
    for private in out_root.glob("*/private"):
        if private.is_dir() and not private.is_symlink():
            shutil.rmtree(private)


def fixture_hashes(target: dict, plugin_dir: Path) -> dict[str, str]:
    import hashlib

    return {
        rel: hashlib.sha256((plugin_dir / rel).read_bytes()).hexdigest() for rel in target.get("fixtures", [])
    }


@dataclass(frozen=True)
class Layer1Result:
    aa: dict[str, list[Difference]]  # arm id -> differences between two runs of that arm
    ab: list[Difference] | None  # None when an A/A check failed
    same_fixtures: bool

    @property
    def aa_passed(self) -> bool:
        return not any(self.aa.values())


def layer1(target: dict, arms: dict[str, Path], a_id: str, b_id: str, folder: Path) -> Layer1Result:
    """A/A for each arm (two runs, no difference allowed), then A/B on the first runs."""
    aa = {}
    for arm_id, plugin_dir in arms.items():
        for n in (1, 2):
            run_steps(target, plugin_dir, folder / arm_id / f"aa-{n}")
        aa[arm_id] = compare_outputs(folder / arm_id / "aa-1", folder / arm_id / "aa-2")
    same = fixture_hashes(target, arms[a_id]) == fixture_hashes(target, arms[b_id])
    ab = None
    if not any(aa.values()):
        ab = compare_outputs(folder / a_id / "aa-1", folder / b_id / "aa-1")
    return Layer1Result(aa, ab, same)
