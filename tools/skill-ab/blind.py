"""Blind comparison page and `reveal` (skill-ab D-03).

build() writes <experiment>/blind.html from runs/: for each case and run number,
the two arms' outputs go left and right in an order drawn from the seed in
arms.json. The page names no arm or version, makes no network request (CSP), and
shows dashboards in sandboxed iframes. Votes are exported as votes.csv with a
neutral pair id; reveal() maps them back to A and B with the same seed.
"""

import csv
import hashlib
import html
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import compare

TEXT_SUFFIXES: Final = (".md", ".txt", ".csv")
PAGE_SUFFIXES: Final = (".html", ".htm")
VOTES: Final = ("왼쪽", "동률", "오른쪽")
SECTION: Final = "## Blind comparison"
CSP: Final = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; "
    "font-src data:; frame-src about:; connect-src 'none'; form-action 'none'; base-uri 'none'"
)


class BlindError(Exception):
    """The page cannot be built or the votes cannot be read."""


@dataclass(frozen=True)
class Pair:
    id: str
    case: str
    run: str
    left: str  # arm id
    right: str  # arm id


def pairs(folder: Path) -> list[Pair]:
    """Pairs in a fixed order, with sides drawn from the seed: the same list for build and reveal."""
    arms = json.loads((folder / "arms.json").read_text(encoding="utf-8"))
    rng = random.Random(arms["seed"])
    out = []
    runs = folder / "runs"
    for case in sorted(p.name for p in runs.iterdir() if p.is_dir()) if runs.is_dir() else []:
        a_runs = {p.name for p in (runs / case / arms["A"]).glob("r*") if p.is_dir()}
        b_runs = {p.name for p in (runs / case / arms["B"]).glob("r*") if p.is_dir()}
        for run in sorted(a_runs & b_runs, key=lambda r: int(r[1:])):
            a_left = rng.random() < 0.5
            left, right = (arms["A"], arms["B"]) if a_left else (arms["B"], arms["A"])
            out.append(Pair(f"pair-{len(out) + 1:02d}", case, run, left, right))
    return out


def _masker(folder: Path):
    meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    versions = sorted({meta["A"]["version"], meta["B"]["version"]}, key=len, reverse=True)
    exact = re.compile("|".join(re.escape(v) for v in versions)) if versions else None

    def mask(text: str) -> str:
        text = compare.mask(text)
        return exact.sub("*", text) if exact else text

    return mask


def _side(run_dir: Path, mask) -> dict:
    reply = run_dir / "reply.md"
    side = {"reply": mask(reply.read_text(encoding="utf-8", errors="replace")) if reply.is_file() else "", "texts": [],
            "pages": [], "others": []}  # fmt: skip
    files = run_dir / "files"
    for path in sorted(files.rglob("*")) if files.is_dir() else []:
        rel = path.relative_to(files)
        if not path.is_file() or "private" in rel.parts:
            continue
        name = mask(rel.as_posix())
        suffix = path.suffix.lower()
        if suffix in TEXT_SUFFIXES:
            side["texts"].append({"name": name, "body": mask(path.read_text(encoding="utf-8", errors="replace"))})
        elif suffix in PAGE_SUFFIXES:
            side["pages"].append({"name": name, "body": mask(path.read_text(encoding="utf-8", errors="replace"))})
        else:
            side["others"].append(name)
    return side


def build(folder: Path) -> Path:
    mask = _masker(folder)
    data = []
    for pair in pairs(folder):
        runs = folder / "runs" / pair.case
        data.append({"id": pair.id, "case": pair.case, "run": pair.run,
                     "left": _side(runs / pair.left / pair.run, mask), "right": _side(runs / pair.right / pair.run, mask)})  # fmt: skip
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    # The storage key must not show snapshot hashes, so it is a hash of the folder name.
    key = hashlib.sha256(folder.name.encode("utf-8")).hexdigest()[:12]
    page = _PAGE.replace("__CSP__", html.escape(CSP, quote=False)).replace("__KEY__", key).replace("__DATA__", payload)
    target = folder / "blind.html"
    target.write_text(page, encoding="utf-8")
    return target


def reveal(folder: Path, votes_csv: Path) -> dict:
    """Tally the votes per case as A, B, tie; append the tally to verdict.md and write blind_result.json."""
    arms = json.loads((folder / "arms.json").read_text(encoding="utf-8"))
    by_id = {p.id: p for p in pairs(folder)}
    with votes_csv.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if rows and not {"pair", "vote"} <= set(rows[0]):
        raise BlindError(f"{votes_csv.name}: expected columns pair and vote")
    tally: dict[str, dict[str, int]] = {}
    for row in rows:
        pair = by_id.get(row["pair"])
        if pair is None:
            raise BlindError(f"Unknown pair {row['pair']!r}; was the page built from this experiment?")
        if row["vote"] not in VOTES:
            raise BlindError(f"{row['pair']}: vote must be one of {', '.join(VOTES)}")
        counts = tally.setdefault(pair.case, {"A": 0, "B": 0, "tie": 0})
        if row["vote"] == "동률":
            counts["tie"] += 1
        else:
            arm = pair.left if row["vote"] == "왼쪽" else pair.right
            counts["A" if arm == arms["A"] else "B"] += 1
    total = {case: len([p for p in by_id.values() if p.case == case]) for case in {p.case for p in by_id.values()}}
    result = {"votes": len(rows), "pairs": len(by_id), "cases": {
        case: {**tally.get(case, {"A": 0, "B": 0, "tie": 0}), "pairs": n} for case, n in sorted(total.items())}}  # fmt: skip
    (folder / "blind_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_section(folder / "verdict.md", result)
    return result


def _write_section(verdict_md: Path, result: dict) -> None:
    lines = [SECTION, "", f"{result['votes']} votes on {result['pairs']} pairs.", "",
             "| Case | Pairs | A preferred | B preferred | Tie | Not voted |", "|---|---|---|---|---|---|"]  # fmt: skip
    for case, c in result["cases"].items():
        lines.append(f"| {case} | {c['pairs']} | {c['A']} | {c['B']} | {c['tie']} | {c['pairs'] - c['A'] - c['B'] - c['tie']} |")
    text = verdict_md.read_text(encoding="utf-8")
    head = text.split(SECTION)[0].rstrip("\n")
    verdict_md.write_text(head + "\n\n" + "\n".join(lines) + "\n", encoding="utf-8")


_PAGE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="__CSP__">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Blind comparison</title>
<style>
  :root { color-scheme: light dark; --line: #8884; --muted: #888; }
  body { font: 14px/1.5 system-ui, sans-serif; margin: 0 auto; max-width: 1500px; padding: 16px; }
  header { position: sticky; top: 0; background: Canvas; padding: 8px 0; border-bottom: 1px solid var(--line); z-index: 1; }
  section.pair { border: 1px solid var(--line); border-radius: 8px; margin: 16px 0; padding: 12px; }
  .cols { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  .col h3 { margin: 4px 0; }
  pre { white-space: pre-wrap; word-break: break-word; background: #8881; padding: 8px; border-radius: 6px;
        max-height: 420px; overflow: auto; }
  iframe { width: 100%; height: 520px; border: 1px solid var(--line); border-radius: 6px; background: white; }
  details { margin: 6px 0; }
  .vote { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  .vote textarea { flex: 1; min-width: 240px; min-height: 2.5em; }
  .muted { color: var(--muted); }
</style>
</head>
<body>
<header>
  <strong>Blind comparison</strong>
  <span class="muted">Versions are hidden. Vote per pair, then export votes.csv and run reveal.</span>
  <span id="progress"></span>
  <button id="export" type="button">Export votes.csv</button>
</header>
<main id="pairs"></main>
<script id="data" type="application/json">__DATA__</script>
<script>
"use strict";
const DATA = JSON.parse(document.getElementById("data").textContent);
const STORE = "skill-ab-votes-__KEY__";
const VOTES = ["왼쪽", "동률", "오른쪽"];
let votes = {};
try { votes = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) { votes = {}; }
function save() { try { localStorage.setItem(STORE, JSON.stringify(votes)); } catch (e) {} progress(); }
function el(tag, attrs, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
  for (const kid of kids) node.append(kid);
  return node;
}
function side(label, s) {
  const col = el("div", { class: "col" }, el("h3", {}, label));
  col.append(el("details", { open: "" }, el("summary", {}, "Reply"), el("pre", {}, s.reply || "(none)")));
  for (const t of s.texts) col.append(el("details", { open: "" }, el("summary", {}, t.name), el("pre", {}, t.body)));
  for (const p of s.pages) {
    const frame = el("iframe", { sandbox: "allow-scripts", title: p.name });
    frame.srcdoc = p.body;
    col.append(el("details", {}, el("summary", {}, p.name), frame));
  }
  if (s.others.length) col.append(el("p", { class: "muted" }, "Other files: " + s.others.join(", ")));
  return col;
}
function progress() {
  const done = DATA.filter(p => votes[p.id] && votes[p.id].vote).length;
  document.getElementById("progress").textContent = ` ${done}/${DATA.length} voted `;
}
const main = document.getElementById("pairs");
for (const p of DATA) {
  const box = el("section", { class: "pair" }, el("h2", {}, `${p.id} · ${p.case} · ${p.run}`));
  box.append(el("div", { class: "cols" }, side("왼쪽", p.left), side("오른쪽", p.right)));
  const vote = el("div", { class: "vote" }, el("strong", {}, "더 나은 쪽:"));
  for (const v of VOTES) {
    const input = el("input", { type: "radio", name: p.id, value: v });
    if (votes[p.id] && votes[p.id].vote === v) input.checked = true;
    input.addEventListener("change", () => { votes[p.id] = { ...(votes[p.id] || {}), vote: v }; save(); });
    vote.append(el("label", {}, input, " " + v));
  }
  const note = el("textarea", { placeholder: "note" });
  note.value = (votes[p.id] && votes[p.id].note) || "";
  note.addEventListener("input", () => { votes[p.id] = { ...(votes[p.id] || {}), note: note.value }; save(); });
  vote.append(note);
  box.append(vote);
  main.append(box);
}
function cell(text) { return /[",\\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text; }
document.getElementById("export").addEventListener("click", () => {
  const rows = [["pair", "case", "run", "vote", "note"]];
  for (const p of DATA) {
    const v = votes[p.id];
    if (v && v.vote) rows.push([p.id, p.case, p.run, v.vote, v.note || ""]);
  }
  const blob = new Blob(["\\ufeff" + rows.map(r => r.map(cell).join(",")).join("\\n") + "\\n"], { type: "text/csv" });
  const a = el("a", { download: "votes.csv" });
  a.href = URL.createObjectURL(blob);
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
progress();
</script>
</body>
</html>
"""
