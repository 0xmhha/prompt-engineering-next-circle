"""Build the two offline HTML dashboards of a verified find-attrition-signals run.

    python3 make_dashboard.py --run <run folder> [--overwrite]

Reads <run>/calc.csv and <run>/summary.json (written by verify.py). Refuses when verify.py did not pass or when
calc.csv changed after it ran. Writes:

    <run>/private/dashboard_hr.html   HR only: person rows by pseudonym, filters that only show or hide rows
    <run>/dashboard_share.html        may leave HR: per-team counts only, no person rows, no pseudonyms

Before writing, it reads the data back out of both pages and checks that the shared page holds no pseudonym or
employee number, that the HR page holds no employee number, and that every count equals calc.csv (C-09).

Exit codes: 0 written, 1 unexpected error, 2 input refused, 4 privacy or count check failed (nothing written).
"""

import argparse
import csv
import hashlib
import html
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
GRADES = ("상", "중", "하", "미정")
LABELS = ("보상 점검 대상", "근태 확인")
DIMS = ("rating", "growth", "pay", "workload")
DIM_NAMES = {"rating": "평가", "growth": "성장", "pay": "보상", "workload": "업무량"}
CALC_HEADER = ["pid", "team", "scope", "rating", "growth", "pay", "workload", "judged", "fired",
               "risk_grade", "grade", "labels"]


class Refused(Exception):
    pass


class CheckFailed(Exception):
    pass


def load(run):
    calc_path, sum_path = run / "calc.csv", run / "summary.json"
    if not calc_path.exists() or not sum_path.exists():
        raise Refused(f"{run} needs calc.csv and summary.json; run find-attrition-signals and verify.py first")
    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    if not summary.get("verified"):
        raise Refused("summary.json says calc.csv did not pass verify.py; fix the differences first")
    data = calc_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != summary.get("calc_sha256"):
        raise Refused("calc.csv changed after verify.py ran; run verify.py again")
    verify_txt = (run / "verify.txt").read_text(encoding="utf-8") if (run / "verify.txt").exists() else ""
    if "calc.csv: 0 differences" not in verify_txt:
        raise Refused("verify.txt does not report 0 differences; run verify.py again")
    rows = list(csv.DictReader(data.decode("utf-8").splitlines()))
    if not rows or list(rows[0].keys()) != CALC_HEADER:
        raise Refused("calc.csv does not have the expected columns")
    ids = set()
    idmap = run / "private" / "id_map.csv"
    if idmap.exists():
        with open(idmap, encoding="utf-8", newline="") as f:
            ids = {r["employee_number"] for r in csv.DictReader(f) if r.get("employee_number")}
    return rows, summary, ids


def team_counts(rows):
    teams = {}
    for r in rows:
        t = teams.setdefault(r["team"], Counter())
        t["people"] += 1
        if r["scope"] != "대상":
            t["not_in_scope"] += 1
            continue
        t["in_scope"] += 1
        t[r["grade"] or "none"] += 1
        for lab in r["labels"].split(";") if r["labels"] else []:
            t[lab] += 1
    keys = ("people", "not_in_scope", "in_scope") + GRADES + LABELS
    return [{"team": k, **{f: v.get(f, 0) for f in keys}} for k, v in sorted(teams.items())]


def totals(rows):
    ins = [r for r in rows if r["scope"] == "대상"]
    return {"people": len(rows), "not_in_scope": len(rows) - len(ins), "in_scope": len(ins),
            **{g: sum(r["grade"] == g for r in ins) for g in GRADES},
            **{lab: sum(lab in r["labels"].split(";") for r in ins) for lab in LABELS}}


def summary_line(summary, tot):
    parts = [f"기준일 {summary['reference_date']}",
             f"대상 {tot['in_scope']}명 (대상 아님 {tot['not_in_scope']}명)",
             "상 {상} · 중 {중} · 하 {하} · 미정 {미정}".format(**tot),
             f"보상 점검 대상 {tot['보상 점검 대상']} · 근태 확인 {tot['근태 확인']}"]
    c = summary.get("check")
    check = (f"자발적 퇴사자 {c['voluntary_leavers']}명 중 {c['recall']}명이 상·중({c['recall_pct']}%), 상 등급 배수 {c['lift']}"
             if c else "퇴사 기록이 없어 실제 퇴사와 비교하지 않음")
    return parts, check


# ---------------------------------------------------------------- HTML

CSS = """
:root{color-scheme:light;--surface:#fff;--surface-2:#f6f6f6;--line:#e2e2e2;--text:#191919;--text-2:#666;
--s1:#cce3fd;--s2:#9dc8f7;--s3:#6aabf1;--s4:#338ced;--s4-text:#fff;--accent:#257de0}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#191919;--surface-2:#222;--line:#383838;
--text:#efefef;--text-2:#9c9c9c;--s1:#0e3d7e;--s2:#1757ac;--s3:#2370cd;--s4:#338ced;--s4-text:#fff;--accent:#338ced}}
body{margin:0;background:var(--surface)}
.viz-root{font:14px/1.5 system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;color:var(--text);
background:var(--surface);padding:24px;max-width:1200px;margin:0 auto}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}
.sub{color:var(--text-2);margin:0 0 16px}
.tiles{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.tile{background:var(--surface-2);border-radius:8px;padding:8px 12px}.tile b{display:block;font-size:18px}
.tile span{color:var(--text-2);font-size:12px}
.note{color:var(--text-2);font-size:12px;margin:8px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:right;white-space:nowrap}
th{color:var(--text-2);font-weight:600;position:sticky;top:0;background:var(--surface)}
th:first-child,td:first-child,td.l,th.l{text-align:left}
td.h1{background:var(--s1)}td.h2{background:var(--s2)}td.h3{background:var(--s3)}td.h4{background:var(--s4);color:var(--s4-text)}
.filters{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:8px 0 12px}
select,button{font:inherit;color:var(--text);background:var(--surface-2);border:1px solid var(--line);border-radius:6px;padding:4px 8px}
.tag{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:0 6px;margin-right:4px;font-size:12px}
.hit{font-weight:700}.na{color:var(--text-2)}
"""


def heat_class(v, vmax):
    """Sequential shade by share of the column maximum; text stays in the text ink except on the darkest step."""
    if not v or not vmax:
        return ""
    q = v / vmax
    return " class=\"h4\"" if q > 0.75 else " class=\"h3\"" if q > 0.5 else " class=\"h2\"" if q > 0.25 else " class=\"h1\""


def page(title, body, data):
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")
    return ("<!DOCTYPE html>\n<html lang=\"ko\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'\">"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body><div class=\"viz-root\">{body}</div>"
            f"<script type=\"application/json\" id=\"data\">{payload}</script></body></html>\n")


def header_block(title, summary, tot):
    parts, check = summary_line(summary, tot)
    tiles = "".join(f"<div class=\"tile\"><b>{tot[g]}</b><span>{g}</span></div>" for g in GRADES)
    tiles += "".join(f"<div class=\"tile\"><b>{tot[lab]}</b><span>{lab}</span></div>" for lab in LABELS)
    warn = ""
    c = summary.get("check")
    if c and c.get("over_cap"):
        warn = (f"<p class=\"note\">위험 규칙으로 상·중이 된 사람이 검증 대상의 {c['flagged_risk_pct']}%로 50%를 넘었습니다. "
                "등급은 그대로 둡니다.</p>")
    return (f"<h1>{html.escape(title)}</h1><p class=\"sub\">{html.escape(' · '.join(parts))}</p>"
            f"<div class=\"tiles\">{tiles}</div><p class=\"note\">{html.escape(check)}</p>{warn}"
            "<p class=\"note\">등급은 신호가 겹친 순서이며 퇴사 확률이 아닙니다. 보상 점검 대상은 하에서 중으로 올립니다. "
            "근태 확인은 등급을 바꾸지 않습니다.</p>")


def team_table(teams):
    cols = ("in_scope",) + GRADES + LABELS
    names = {"in_scope": "대상"}
    vmax = {c: max((t[c] for t in teams), default=0) for c in cols}
    head = "<tr><th>팀</th>" + "".join(f"<th>{names.get(c, c)}</th>" for c in cols) + "</tr>"
    body = ""
    for t in teams:
        cells = "".join(
            f"<td{'' if c == 'in_scope' else heat_class(t[c], vmax[c])} title=\"{html.escape(t['team'])} · {names.get(c, c)} {t[c]}명\">{t[c]}</td>"
            for c in cols)
        body += f"<tr><td>{html.escape(t['team'])}</td>{cells}</tr>"
    return f"<table><thead>{head}</thead><tbody>{body}</tbody></table>"


def share_html(summary, rows):
    tot, teams = totals(rows), team_counts(rows)
    title = f"퇴사 신호 팀별 현황 ({summary['reference_date']})"
    body = header_block(title, summary, tot)
    body += ("<h2>팀별 등급과 라벨</h2><p class=\"note\">칸의 색은 열마다 가장 큰 값에 대한 비율입니다. "
             "개인 단위 내용은 HR용 화면에만 있습니다.</p>" + team_table(teams))
    return page(title, body, {"reference_date": summary["reference_date"], "totals": tot, "teams": teams})


HR_JS = """
<script>
(function(){
  var rows=[].slice.call(document.querySelectorAll('#people tbody tr'));
  var g=document.getElementById('f-grade'),t=document.getElementById('f-team'),l=document.getElementById('f-label');
  var n=document.getElementById('shown');
  function apply(){
    var c=0;
    rows.forEach(function(r){
      var ok=(!g.value||r.dataset.grade===g.value)&&(!t.value||r.dataset.team===t.value)&&
             (!l.value||(';'+r.dataset.labels+';').indexOf(';'+l.value+';')>=0);
      r.hidden=!ok; if(ok)c++;
    });
    n.textContent=c;
  }
  [g,t,l].forEach(function(s){s.addEventListener('change',apply)});
  document.getElementById('f-clear').addEventListener('click',function(){g.value=t.value=l.value='';apply()});
  apply();
})();
</script>
"""


def hr_html(summary, rows):
    tot, teams = totals(rows), team_counts(rows)
    title = f"퇴사 신호 HR 화면 ({summary['reference_date']})"
    body = header_block(title, summary, tot)
    body += "<p class=\"note\">HR 담당자만 봅니다. 이 파일을 다른 사람에게 보내지 마세요. 가명과 사번의 대응은 같은 폴더의 id_map.csv에만 있습니다.</p>"
    body += "<h2>팀별 등급과 라벨</h2>" + team_table(teams)
    opt = lambda vals: "<option value=\"\">전체</option>" + "".join(
        f"<option value=\"{html.escape(v)}\">{html.escape(v)}</option>" for v in vals)
    team_names = sorted({r["team"] for r in rows})
    body += ("<h2>사람별 신호</h2><div class=\"filters\">"
             f"<label>등급 <select id=\"f-grade\">{opt(GRADES + ('대상 아님',))}</select></label>"
             f"<label>팀 <select id=\"f-team\">{opt(team_names)}</select></label>"
             f"<label>라벨 <select id=\"f-label\">{opt(LABELS)}</select></label>"
             "<button id=\"f-clear\" type=\"button\">필터 지우기</button>"
             "<span class=\"note\">표시 <b id=\"shown\"></b>명. 필터는 행을 보이고 숨기기만 하고 등급을 다시 계산하지 않습니다.</span></div>")
    head = ("<tr><th class=\"l\">가명</th><th class=\"l\">팀</th><th class=\"l\">등급</th><th class=\"l\">위험 규칙 등급</th>"
            + "".join(f"<th>{DIM_NAMES[d]}</th>" for d in DIMS) + "<th>걸린/판정</th><th class=\"l\">라벨</th></tr>")
    order = {g: i for i, g in enumerate(GRADES)}
    def key(r):
        return (r["scope"] != "대상", order.get(r["grade"], 9), -int(r["fired"] or 0), r["pid"])
    trs = ""
    for r in sorted(rows, key=key):
        grade = r["grade"] if r["scope"] == "대상" else "대상 아님"
        dims = "".join(
            f"<td class=\"{'hit' if r[d] == '1' else 'na' if r[d] in ('NA', 'LOST', '') else ''}\">"
            f"{ {'1': '걸림', '0': '-', 'NA': '해당 없음', 'LOST': '손실', '': ''}.get(r[d], html.escape(r[d])) }</td>"
            for d in DIMS)
        labels = "".join(f"<span class=\"tag\">{html.escape(x)}</span>" for x in r["labels"].split(";") if x)
        jf = f"{r['fired']}/{r['judged']}" if r["scope"] == "대상" else ""
        trs += (f"<tr data-grade=\"{html.escape(grade)}\" data-team=\"{html.escape(r['team'])}\" data-labels=\"{html.escape(r['labels'])}\">"
                f"<td class=\"l\">{r['pid']}</td><td class=\"l\">{html.escape(r['team'])}</td><td class=\"l\">{html.escape(grade)}</td>"
                f"<td class=\"l\">{html.escape(r['risk_grade'])}</td>{dims}<td>{jf}</td><td class=\"l\">{labels}</td></tr>")
    body += f"<table id=\"people\"><thead>{head}</thead><tbody>{trs}</tbody></table>"
    data = {"reference_date": summary["reference_date"], "totals": tot, "teams": teams,
            "people": [{k: r[k] for k in ("pid", "team", "scope", "grade", "risk_grade", "labels")} for r in rows]}
    return page(title, body, data) .replace("</body>", HR_JS + "</body>")


# ---------------------------------------------------------------- checks

def embedded(text):
    m = re.search(r'<script type="application/json" id="data">(.*?)</script>', text, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


def check_pages(share, hr, rows, summary, ids):
    problems = []
    if re.search(r"\bP-\d+\b", share):
        problems.append("dashboard_share.html: pseudonym")
    for name, text in (("dashboard_share.html", share), ("dashboard_hr.html", hr)):
        tokens = set(re.findall(r"[\w.]+", text))
        if ids & tokens:
            problems.append(f"{name}: employee number")
    want_tot, want_teams = totals(rows), team_counts(rows)
    for name, text in (("dashboard_share.html", share), ("dashboard_hr.html", hr)):
        d = embedded(text)
        if d["totals"] != want_tot or d["teams"] != want_teams:
            problems.append(f"{name}: counts differ from calc.csv")
    if summary.get("grades") and {g: want_tot[g] for g in GRADES} != summary["grades"]:
        problems.append("calc.csv grade counts differ from summary.json")
    d = embedded(hr)
    if len(d["people"]) != len(rows) or hr.count("<tr data-grade=") != len(rows):
        problems.append("dashboard_hr.html: person rows differ from calc.csv")
    if "<tr data-grade=" in share or "people" in embedded(share):
        problems.append("dashboard_share.html: person rows")
    if re.search(r"(?:src|href)\s*=\s*[\"'](?:https?:)?//", share + hr):
        problems.append("a page loads something from the network")
    return problems


def build(run, overwrite=False):
    run = Path(run).resolve()
    if run == PLUGIN_ROOT or PLUGIN_ROOT in run.parents:
        raise Refused(f"the run folder is inside the plugin folder ({PLUGIN_ROOT})")
    rows, summary, ids = load(run)
    share_path, hr_path = run / "dashboard_share.html", run / "private" / "dashboard_hr.html"
    if not overwrite and (share_path.exists() or hr_path.exists()):
        raise Refused("the dashboards already exist; pass --overwrite to replace them")
    share, hr = share_html(summary, rows), hr_html(summary, rows)
    problems = check_pages(share, hr, rows, summary, ids)
    if problems:
        raise CheckFailed("; ".join(problems))
    (run / "private").mkdir(exist_ok=True)
    os.chmod(run / "private", 0o700)
    share_path.write_text(share, encoding="utf-8")
    hr_path.write_text(hr, encoding="utf-8")
    os.chmod(hr_path, 0o600)
    return share_path, hr_path, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args(argv)
    try:
        share, hr, summary = build(args.run, args.overwrite)
    except Refused as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2
    except CheckFailed as e:
        print(f"Check failed, nothing written: {e}", file=sys.stderr)
        return 4
    print(f"Shared page (team counts only, may leave HR): {share}")
    print(f"HR page (person rows by pseudonym, HR only): {hr}")
    small = [t for t in team_counts(load(Path(args.run))[0]) if 0 < t["in_scope"] < 5]
    if small:
        print(f"Note: {len(small)} teams have fewer than 5 people in scope; their counts on the shared page may point "
              "to a person")
    if not summary.get("grades_possible", True):
        print("Note: this month has no grades; the pages show labels and team sizes only")
    return 0


if __name__ == "__main__":
    sys.exit(main())
