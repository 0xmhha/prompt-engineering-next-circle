"""Blinded holdout generator for hr-insight (Step 5). SEALED: do not copy into the repository.

Builds H_realistic.xlsx, H_null.xlsx and H_shift.xlsx with the Python standard library only,
re-reads them, runs the internal checks and prints only verdicts, paths and SHA-256 digests.
All parameters, seeds and metrics are written to the sealed internal/ folder.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import math
import random
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

SEALED = Path("/tmp/hr-insight-holdout-sealed")
INTERNAL = SEALED / "internal"

AS_OF = date(2026, 4, 30)
AS_OF_S = AS_OF.isoformat()
D90 = AS_OF + timedelta(days=90)     # 2026-07-29
D180 = AS_OF + timedelta(days=180)   # 2026-10-27
OBSERVED_UNTIL = D180.isoformat()
POST_END = date(2026, 7, 31)

N_TOTAL = 715
N_ON_LEAVE = 14
TARGET_VOL90 = 62.0

RATINGS = ["S", "A", "B", "C", "D"]
RNUM = {"S": 5, "A": 4, "B": 3, "C": 2, "D": 1}
RAISE_EXPECTED = {"S": 6.0, "A": 4.5, "B": 3.0, "C": 1.5, "D": 0.5}
NO_RATING_RAISE = 3.0

ACTIVE = "재직"
ON_LEAVE = "휴직"
REGULAR = "정규직"
FIXED = "기간제(계약직)"
VOL, INVOL, CONTRACT = "자발적", "비자발적", "계약만료"

DISTRACTORS = ["work_floor", "seat_zone", "badge_issue_batch"]

SCHEMA: dict[str, list[str]] = {
    "v_employees_current": ["employee_id", "as_of", "name", "division_name", "org_unit_name", "job_family",
                            "grade_level", "grade_title", "role_title", "work_schedule", "employment_type",
                            "contract_end_date", "employment_status", "base_annual_krw10k", "hire_date",
                            "tenure_years", "age", "annual_leave_granted", "annual_leave_used", "last_rating"],
    "hr_employees": ["employee_id", "name", "sex", "birth_date", "hire_date", "hire_type", "recruit_channel",
                     "education", "nationality", "marital_status", "residence_district"],
    "hr_compensation_history": ["comp_id", "employee_id", "effective_from", "effective_to", "base_annual_krw10k",
                                "pay_band_code", "band_min_krw10k", "band_max_krw10k", "change_reason",
                                "change_pct", "recorded_at"],
    "hr_promotion_reviews": ["promotion_review_id", "employee_id", "review_year", "from_level", "to_level",
                             "eligible", "result", "reason", "decided_at", "effective_date"],
    "hr_personnel_actions": ["action_id", "employee_id", "effective_date", "action_type", "description"],
    "hr_performance_reviews": ["review_id", "cycle_id", "employee_id", "reviewer_ref", "status", "self_score",
                               "manager_rating", "final_rating", "finalized_at"],
    "v_attendance_monthly": ["employee_id", "pay_month", "scheduled_days", "attended_days", "overtime_hours",
                             "late_count", "absent_days", "sick_days", "recognized_hours"],
    "hr_leave_requests": ["request_id", "employee_id", "leave_type", "start_date", "requested_days", "status",
                          "requested_at"],
    "hr_training_enrollments": ["enrollment_id", "employee_id", "course_code", "status", "completed_at", "hours"],
    "hr_oncall_shifts": ["oncall_shift_id", "employee_id", "week_start"],
    "hr_surveys": ["survey_id", "closed_at"],
    "hr_survey_questions": ["survey_id", "question_id", "seq", "dimension", "scale"],
    "hr_survey_responses": ["response_id", "survey_id", "employee_id", "status"],
    "hr_survey_answers": ["answer_id", "response_id", "question_id", "employee_id", "value"],
    "퇴사라벨": ["employee_id", "left", "left_any_90d", "left_any_180d", "left_date", "left_type",
              "observed_until", "label_definition"],
}
DATE_COLS = {
    "v_employees_current": ["as_of", "contract_end_date", "hire_date"],
    "hr_employees": ["birth_date", "hire_date"],
    "hr_compensation_history": ["effective_from", "effective_to", "recorded_at"],
    "hr_promotion_reviews": ["decided_at", "effective_date"],
    "hr_personnel_actions": ["effective_date"],
    "hr_performance_reviews": ["finalized_at"],
    "hr_leave_requests": ["start_date", "requested_at"],
    "hr_training_enrollments": ["completed_at"],
    "hr_oncall_shifts": ["week_start"],
    "hr_surveys": ["closed_at"],
    "퇴사라벨": ["left_date", "observed_until"],
}

QUESTIONS = [("Q01", "몰입"), ("Q02", "관리자"), ("Q03", "보상 인식"), ("Q04", "성장"), ("Q05", "동료"),
             ("Q06", "비전"), ("Q07", "워라밸"), ("Q08", "자율성"), ("Q09", "추천의향")]
SURVEYS = [("SV-2025-1", date(2025, 6, 30)), ("SV-2025-2", date(2025, 12, 12)), ("SV-2026-1", date(2026, 6, 26))]
CYCLES = [("2024-H2", date(2024, 12, 31), date(2025, 1, 20)), ("2025-H1", date(2025, 6, 30), date(2025, 7, 18)),
          ("2025-H2", date(2025, 12, 31), date(2026, 1, 20))]
POST_CYCLE = ("2026-H1", date(2026, 6, 30), date(2026, 7, 15))
RAISE_DATES = [date(2024, 4, 1), date(2025, 4, 1), date(2026, 4, 1)]
GRADE_TITLES = {1: "사원", 2: "대리", 3: "과장", 4: "차장", 5: "부장"}
BANDS = {1: (3600, 4800), 2: (4400, 5800), 3: (5400, 7200), 4: (6600, 8800), 5: (8000, 11000)}
DIVISIONS = [("경영지원본부", "경영지원", "MS"), ("제품개발본부", "개발", "DV"), ("플랫폼운영본부", "운영", "OP"),
             ("영업본부", "영업", "SL"), ("연구소", "연구", "RD")]
ROLE_TITLES = {"경영지원": ["재무 담당", "인사 담당", "총무 담당", "법무 담당"],
               "개발": ["백엔드 개발", "프론트엔드 개발", "QA 엔지니어", "모바일 개발"],
               "운영": ["시스템 운영", "고객지원 운영", "인프라 운영", "보안 운영"],
               "영업": ["기업영업", "영업기획", "파트너 영업", "영업지원"],
               "연구": ["데이터 연구", "알고리즘 연구", "선행 연구", "연구 지원"]}
DISTRICTS = ["서울 강남구", "서울 송파구", "서울 마포구", "서울 관악구", "서울 노원구", "경기 성남시",
             "경기 수원시", "경기 고양시", "경기 용인시", "인천 연수구"]
NATIONALITIES = [("대한민국", 0.955), ("베트남", 0.015), ("중국", 0.015), ("미국", 0.015)]
SURNAMES = list("김이박최정강조윤장임한오서신권황안송류홍")
GIVEN = list("민서지현수영준도하윤성우진예은재호태경나혜연동")

# Log-hazard coefficients of the realistic world, per unit of each observable term.
COEF = {"ten": 1.0, "pay": -4.0, "raise": -0.22, "rU": 1.0, "drop": 0.2, "promo": 0.6, "absn": 0.45,
        "ot": 0.2, "lead": 0.45, "fixed": 0.3, "svy_comp": -0.3, "svy_chg": -0.25, "svy_nr": 0.2}
SURVEY_TERMS = ("svy_comp", "svy_chg", "svy_nr")
SHIFT_TERM = "pay"
TERMS = list(COEF)


def ten_curve(t: float) -> float:
    """Smooth Farber-style early-tenure hazard: rises to a peak near 3 months, then decays."""
    return 1.1 * (1.0 - math.exp(-t / 0.08)) * math.exp(-t / 1.6) + 0.35 * math.exp(-t / 8.0)


def rating_u(r: int) -> float:
    return 0.12 * (r - 3) ** 2 - 0.08 * (r - 3)


def months_between(a: date, b: date) -> float:
    return (b - a).days / 30.4375


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def add_months(y: int, m: int, k: int) -> tuple[int, int]:
    idx = y * 12 + (m - 1) + k
    return idx // 12, idx % 12 + 1


def weekdays(y: int, m: int, start_day: int = 1) -> int:
    n = calendar.monthrange(y, m)[1]
    return sum(1 for d in range(start_day, n + 1) if date(y, m, d).weekday() < 5)


def poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    lim, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= lim:
            return k
        k += 1


def iso(d: date | None) -> str:
    return d.isoformat() if d else ""


def pd(s) -> date | None:
    if s is None or s == "":
        return None
    return date.fromisoformat(str(s))


# ---------------------------------------------------------------- organization and pre-as_of data

def build_teams(rng: random.Random) -> list[dict]:
    n_active = N_TOTAL - N_ON_LEAVE
    fixed_sizes = [3, 4, 7, 8, 9, 8]
    rest = n_active - sum(fixed_sizes)
    big: list[int] = []
    while rest > 25:
        s = rng.randint(10, 25)
        if rest - s < 10:
            s = rest - 10
        big.append(s)
        rest -= s
    big.append(rest)
    sizes = fixed_sizes + big
    teams = []
    counters: dict[str, int] = {}
    order = list(range(len(sizes)))
    for i in order:
        div = DIVISIONS[i % len(DIVISIONS)]
        counters[div[0]] = counters.get(div[0], 0) + 1
        teams.append({"division": div[0], "family": div[1], "code": div[2],
                      "name": f"{div[1]}{counters[div[0]]}팀", "active": sizes[i], "leave": 0})
    big_idx = [i for i, t in enumerate(teams) if t["active"] >= 12]
    for k in range(N_ON_LEAVE):
        teams[big_idx[k % len(big_idx)]]["leave"] += 1
    return teams


def synth_name(rng: random.Random) -> str:
    return rng.choice(SURNAMES) + rng.choice(GIVEN) + rng.choice(GIVEN)


def pick_nationality(rng: random.Random) -> str:
    u, acc = rng.random(), 0.0
    for nat, p in NATIONALITIES:
        acc += p
        if u < acc:
            return nat
    return NATIONALITIES[0][0]


def rating_from(z: float) -> str:
    if z < -1.645:
        return "D"
    if z < -0.842:
        return "C"
    if z < 0.385:
        return "B"
    if z < 1.2816:
        return "A"
    return "S"


def gen_pre(seed: int) -> tuple[dict, dict]:
    """Generate employees and every pre-as_of table. Returns (tables, hidden) where hidden holds
    latent draws needed later for post-as_of rows."""
    rng = random.Random(seed)
    teams = build_teams(rng)
    emps = []
    eid = 20001
    for ti, team in enumerate(teams):
        members = []
        for k in range(team["active"] + team["leave"]):
            on_leave = k >= team["active"]
            if rng.random() < 0.16:
                t = rng.uniform(0.04, 1.0)
            else:
                t = min(32.0, 0.04 + rng.expovariate(1 / 6.5))
            if on_leave:
                t = max(t, 1.2 + rng.random())
            members.append({"id": f"E{eid}", "team": ti, "t_draw": t, "on_leave": on_leave})
            eid += 1
        leader = max(members, key=lambda m: m["t_draw"] if not m["on_leave"] else -1)
        for m in members:
            m["leader"] = m is leader
        emps.extend(members)
    hidden: dict = {"emp": {}}
    E = {}
    for m in emps:
        team = teams[m["team"]]
        days = max(14, int(round(m["t_draw"] * 365.25)))
        hire = AS_OF - timedelta(days=days)
        t = days / 365.25
        age_f = 24.0 + 0.95 * t + rng.gauss(0, 3.0)
        age_f = max(age_f, 20.5 + t)
        age_f = min(max(age_f, 21.0), 61.0)
        birth = AS_OF - timedelta(days=int(age_f * 365.25))
        age = AS_OF.year - birth.year - ((AS_OF.month, AS_OF.day) < (birth.month, birth.day))
        g = 1 + int(max(0.0, t + rng.gauss(0, 1.6)) // 4)
        g = min(max(g, 1), 5)
        if m["leader"]:
            g = max(g, 4)
        fixed = (not m["leader"]) and (not m["on_leave"]) and t < 2.0 and rng.random() < 0.35
        perf = rng.gauss(0, 1)
        sex = "여" if rng.random() < 0.42 else "남"
        rec = {"id": m["id"], "team": m["team"], "division": team["division"], "org": team["name"],
               "family": team["family"], "code": team["code"], "hire": hire, "t": t, "birth": birth,
               "age": age, "grade": g, "leader": m["leader"], "on_leave": m["on_leave"], "fixed": fixed,
               "perf": perf, "sex": sex, "name": synth_name(rng)}
        rec["cr"] = min(max(rng.gauss(1.0, 0.10), 0.78), 1.25)
        lo, hi = BANDS[g]
        rec["base"] = int(round((lo + hi) / 2 * rec["cr"]))
        if fixed:
            rec["contract_end"] = AS_OF + timedelta(days=rng.randint(10, 420))
        else:
            rec["contract_end"] = None
        if rec["family"] == "운영":
            rec["schedule"] = "교대" if rng.random() < 0.4 else ("유연근무" if rng.random() < 0.2 else "주간")
        else:
            rec["schedule"] = "유연근무" if rng.random() < 0.25 else "주간"
        rec["role"] = "팀장" if m["leader"] else rng.choice(ROLE_TITLES[rec["family"]])
        E[rec["id"]] = rec
    ids = list(E)

    tables: dict[str, list[dict]] = {k: [] for k in SCHEMA}
    hidden["E"] = E

    # performance reviews (pre cycles)
    ridx = 1
    for e in E.values():
        e["ratings"] = {}
        for cyc, end, fin in CYCLES:
            if e["hire"] > end - timedelta(days=90):
                continue
            z = 0.8 * e["perf"] + 0.6 * rng.gauss(0, 1)
            mgr = rating_from(z)
            final = mgr
            if rng.random() < 0.08:
                i = RATINGS.index(mgr) + rng.choice([-1, 1])
                final = RATINGS[min(max(i, 0), 4)]
            e["ratings"][cyc] = final
            tables["hr_performance_reviews"].append({
                "review_id": f"PR{ridx:06d}", "cycle_id": cyc, "employee_id": e["id"],
                "reviewer_ref": f"RV-{e['code']}-{e['team'] + 100}", "status": "확정",
                "self_score": min(5, max(1, RNUM[final] + rng.choice([0, 0, 1, 1, -1]))),
                "manager_rating": mgr, "final_rating": final, "finalized_at": iso(fin + timedelta(days=rng.randint(0, 6)))})
            ridx += 1
    hidden["ridx"] = ridx

    # promotion reviews and promotions (2025 and 2026 rounds, plus a late 2026 batch with future effect)
    pidx = 1
    for e in E.values():
        e["promoted_2026"] = False
        e["promotions"] = []
    for e in E.values():
        if e["on_leave"]:
            continue
        last = e["ratings"].get("2025-H2") or e["ratings"].get("2025-H1")
        score = e["perf"] + 0.7 * rng.gauss(0, 1)
        # 2025 round
        if e["t"] >= 3.0 and e["grade"] < 5 and rng.random() < 0.22:
            ok = score > 0.1
            g_from = e["grade"] if not ok else max(1, e["grade"] - 1)
            if ok and e["grade"] == 1:
                ok = False
                g_from = 1
            res = "승진" if ok else "보류"
            tables["hr_promotion_reviews"].append({
                "promotion_review_id": f"PM{pidx:05d}", "employee_id": e["id"], "review_year": 2025,
                "from_level": f"G{g_from}", "to_level": f"G{g_from + 1}", "eligible": "Y", "result": res,
                "reason": "평가 기준 충족" if ok else rng.choice(["평가 미달", "승진 TO 부족", "체류 연한 미충족"]),
                "decided_at": "2025-02-20", "effective_date": "2025-03-01"})
            pidx += 1
            if ok:
                e["promotions"].append(date(2025, 3, 1))
        # 2026 main round or late batch
        if e["t"] >= 2.0 and rng.random() < 0.3:
            late = rng.random() < 0.3
            ok = score > 0.0 and not (last in ("C", "D"))
            if late:
                if e["grade"] >= 5:
                    continue
                res = "통과" if ok else "보류"
                decided, eff = "2026-04-20", "2026-05-01"
                g_from = e["grade"]
                e["late_pass"] = ok
            else:
                if ok and e["grade"] >= 2:
                    g_from = e["grade"] - 1
                    res = "승진"
                    e["promoted_2026"] = True
                    e["promotions"].append(date(2026, 3, 1))
                elif e["grade"] < 5:
                    g_from = e["grade"]
                    res = "보류"
                    ok = False
                else:
                    continue
                decided, eff = "2026-02-20", "2026-03-01"
            tables["hr_promotion_reviews"].append({
                "promotion_review_id": f"PM{pidx:05d}", "employee_id": e["id"], "review_year": 2026,
                "from_level": f"G{g_from}", "to_level": f"G{g_from + 1}", "eligible": "Y", "result": res,
                "reason": "평가 기준 충족" if ok else rng.choice(["평가 미달", "승진 TO 부족", "역량 평가 보완 필요"]),
                "decided_at": decided, "effective_date": eff})
            pidx += 1
    hidden["pidx"] = pidx

    # compensation history
    cidx = 1
    for e in E.values():
        rows = []
        steps = []  # (date, reason, pct, grade)
        g_now = e["grade"]
        for rd in RAISE_DATES:
            if e["hire"] <= rd - timedelta(days=90):
                rating = None
                for cyc, end, fin in reversed(CYCLES):
                    if fin < rd and cyc in e["ratings"]:
                        rating = e["ratings"][cyc]
                        break
                exp_r = RAISE_EXPECTED[rating] if rating else NO_RATING_RAISE
                pct = round(max(0.0, exp_r + rng.gauss(0, 1.2)), 1)
                steps.append((rd, "정기인상", pct))
        for pdte in e["promotions"]:
            steps.append((pdte, "승진", round(rng.uniform(5.5, 8.5), 1)))
        steps.sort(key=lambda s: s[0])
        steps = [s for s in steps if s[0] > e["hire"]]
        # back-compute grades: promotions raise the grade by one at their date
        n_prom_after = lambda d: sum(1 for p in e["promotions"] if p > d)
        base = float(e["base"])
        bases = [base]
        for s in reversed(steps):
            base = base / (1 + s[2] / 100.0)
            bases.append(base)
        bases.reverse()  # bases[0] at hire, bases[i+1] after steps[i]
        points = [(e["hire"], "입사", None)] + steps
        for i, (d, reason, pct) in enumerate(points):
            g = max(1, g_now - n_prom_after(d))
            lo, hi = BANDS[g]
            nxt = points[i + 1][0] - timedelta(days=1) if i + 1 < len(points) else None
            rec_at = d - timedelta(days=rng.randint(1, 12)) if reason != "입사" else d
            rows.append({"comp_id": f"CP{cidx:06d}", "employee_id": e["id"], "effective_from": iso(d),
                         "effective_to": iso(nxt), "base_annual_krw10k": int(round(bases[i])),
                         "pay_band_code": f"{e['code']}-G{g}", "band_min_krw10k": lo, "band_max_krw10k": hi,
                         "change_reason": reason, "change_pct": "" if pct is None else pct,
                         "recorded_at": iso(rec_at)})
            cidx += 1
        rows[-1]["base_annual_krw10k"] = e["base"]
        e["comp_rows"] = rows
        tables["hr_compensation_history"].extend(rows)
    hidden["cidx"] = cidx

    # personnel actions (pre)
    aidx = 1
    lead_change: dict[int, date] = {}
    for ti in range(len(teams)):
        if rng.random() < 0.35:
            lead_change[ti] = AS_OF - timedelta(days=rng.randint(10, 720))
    for e in E.values():
        tables["hr_personnel_actions"].append({"action_id": f"PA{aidx:06d}", "employee_id": e["id"],
                                               "effective_date": iso(e["hire"]), "action_type": "입사",
                                               "description": f"{e['org']} 입사"})
        aidx += 1
        for pdte in e["promotions"]:
            tables["hr_personnel_actions"].append({"action_id": f"PA{aidx:06d}", "employee_id": e["id"],
                                                   "effective_date": iso(pdte), "action_type": "승진",
                                                   "description": "정기 승진"})
            aidx += 1
        if e["t"] > 2 and rng.random() < 0.12:
            d = AS_OF - timedelta(days=rng.randint(30, int(min(e["t"], 6) * 365)))
            tables["hr_personnel_actions"].append({"action_id": f"PA{aidx:06d}", "employee_id": e["id"],
                                                   "effective_date": iso(d), "action_type": "부서이동",
                                                   "description": f"{e['org']}(으)로 전입"})
            aidx += 1
        lc = lead_change.get(e["team"])
        if lc and lc > e["hire"] and not e["leader"]:
            tables["hr_personnel_actions"].append({"action_id": f"PA{aidx:06d}", "employee_id": e["id"],
                                                   "effective_date": iso(lc), "action_type": "팀장변경",
                                                   "description": f"{e['org']} 팀장 변경"})
            aidx += 1
    hidden["aidx"] = aidx
    hidden["teams"] = teams

    # attendance (pre months 2025-05 .. 2026-04)
    for e in E.values():
        e["abs_rate"] = rng.gammavariate(0.8, 0.35)
        e["abs_trend"] = math.exp(rng.gauss(0, 0.7))
        e["ot_base"] = rng.gammavariate(3.0, 6.0 if e["family"] in ("운영", "개발") else 4.0)
        e["ot_trend"] = math.exp(rng.gauss(0, 0.3))
        e["late_rate"] = rng.gammavariate(1.0, 0.6)
        e["leave_start"] = None
        if e["on_leave"]:
            y, mth = add_months(2025, 11, rng.randint(0, 4))
            e["leave_start"] = date(y, mth, 1)
            e["leave_type"] = rng.choice(["육아휴직", "병가", "육아휴직"])
    for e in E.values():
        for k in range(12):
            y, mth = add_months(2025, 5, k)
            row = att_row(rng, e, y, mth, recent=(k >= 9), post_factor=None)
            if row:
                tables["v_attendance_monthly"].append(row)

    # leave requests (pre)
    lidx = 1
    for e in E.values():
        start_window = max(e["hire"], date(2025, 5, 1))
        if e["on_leave"]:
            tables["hr_leave_requests"].append({"request_id": f"LV{lidx:06d}", "employee_id": e["id"],
                                                "leave_type": e["leave_type"], "start_date": iso(e["leave_start"]),
                                                "requested_days": 180 if e["leave_type"] == "육아휴직" else 60,
                                                "status": "승인", "requested_at": iso(e["leave_start"] - timedelta(days=30))})
            lidx += 1
        span = (AS_OF - start_window).days
        n = poisson(rng, 7.0 * span / 365.0)
        for _ in range(n):
            st = start_window + timedelta(days=rng.randint(0, max(0, span - 1)))
            if e["leave_start"] and st >= e["leave_start"]:
                continue
            while st.weekday() >= 5:
                st += timedelta(days=1)
            if st > AS_OF:
                continue
            late = rng.random() < 0.03
            req = st + timedelta(days=rng.randint(1, 3)) if late else st - timedelta(days=rng.randint(1, 20))
            if req > AS_OF:
                req = st
            u = rng.random()
            status = "승인" if u < 0.9 else ("반려" if u < 0.95 else "취소")
            tables["hr_leave_requests"].append({"request_id": f"LV{lidx:06d}", "employee_id": e["id"],
                                                "leave_type": "연차", "start_date": iso(st),
                                                "requested_days": rng.choice([1, 1, 1, 2, 3, 0.5]),
                                                "status": status, "requested_at": iso(req)})
            lidx += 1
        # protected / health leave (zero causal weight)
        pr = []
        if rng.random() < 0.06:
            pr.append(("병가", rng.randint(2, 10)))
        if e["sex"] == "여" and 25 <= e["age"] <= 42 and rng.random() < 0.04:
            pr.append(("출산휴가", 90))
        if 28 <= e["age"] <= 45 and rng.random() < 0.025:
            pr.append(("육아휴직", 30))
        if rng.random() < 0.03:
            pr.append(("가족돌봄휴가", rng.randint(1, 5)))
        for lt, days in pr:
            st = start_window + timedelta(days=rng.randint(0, max(0, span - 1)))
            if st > AS_OF - timedelta(days=1):
                continue
            tables["hr_leave_requests"].append({"request_id": f"LV{lidx:06d}", "employee_id": e["id"],
                                                "leave_type": lt, "start_date": iso(st), "requested_days": days,
                                                "status": "승인", "requested_at": iso(st - timedelta(days=rng.randint(0, 14)))})
            lidx += 1
    hidden["lidx"] = lidx

    # training (pre)
    tidx = 1
    for e in E.values():
        for _ in range(poisson(rng, 2.2)):
            d = max(e["hire"], date(2025, 5, 1)) + timedelta(days=rng.randint(0, 300))
            if d > AS_OF:
                continue
            u = rng.random()
            status = "완료" if u < 0.8 else ("수강중" if u < 0.92 else "취소")
            tables["hr_training_enrollments"].append({"enrollment_id": f"TR{tidx:06d}", "employee_id": e["id"],
                                                      "course_code": f"TR-{rng.randint(101, 140)}", "status": status,
                                                      "completed_at": iso(d) if status == "완료" else "",
                                                      "hours": rng.choice([2, 4, 8, 8, 16, 24])})
            tidx += 1
    hidden["tidx"] = tidx

    # on-call (pre)
    oidx = 1
    for e in E.values():
        e["oncall"] = e["family"] in ("운영", "개발") and rng.random() < 0.4 and not e["on_leave"]
        if not e["oncall"]:
            continue
        wk = date(2025, 5, 5)
        while wk <= AS_OF:
            if wk >= e["hire"] and rng.random() < 0.22:
                tables["hr_oncall_shifts"].append({"oncall_shift_id": f"OC{oidx:06d}", "employee_id": e["id"],
                                                   "week_start": iso(wk)})
                oidx += 1
            wk += timedelta(days=7)
    hidden["oidx"] = oidx

    # surveys (pre waves)
    for sid, closed in SURVEYS:
        tables["hr_surveys"].append({"survey_id": sid, "closed_at": iso(closed)})
        for seq, (qid, dim) in enumerate(QUESTIONS, start=1):
            tables["hr_survey_questions"].append({"survey_id": sid, "question_id": qid, "seq": seq,
                                                  "dimension": dim, "scale": "nps0_10" if qid == "Q09" else "likert5"})
    sidx = {"resp": 1, "ans": 1}
    for e in E.values():
        e["sat1"] = rng.gauss(0, 1)
        e["sat2"] = 0.7 * e["sat1"] + 0.71 * rng.gauss(0, 1)
    for wave, (sid, closed) in enumerate(SURVEYS[:2]):
        for e in E.values():
            if e["hire"] > closed - timedelta(days=30):
                continue
            s = e["sat1"] if wave == 0 else e["sat2"]
            if e["leave_start"] and e["leave_start"] < closed:
                continue
            responded = rng.random() < 0.80 + 0.04 * max(-2.0, min(2.0, s))
            add_response(tables, sidx, rng, sid, e, responded, s)
    hidden["sidx"] = sidx

    # employees and snapshot
    for e in E.values():
        nat = pick_nationality(rng)
        tables["hr_employees"].append({"employee_id": e["id"], "name": e["name"], "sex": e["sex"],
                                       "birth_date": iso(e["birth"]), "hire_date": iso(e["hire"]),
                                       "hire_type": "신입" if e["age"] - e["t"] < 30 and rng.random() < 0.7 else "경력",
                                       "recruit_channel": rng.choice(["공개채용", "추천", "채용플랫폼", "헤드헌팅", "산학연계"]),
                                       "education": rng.choice(["학사", "학사", "학사", "석사", "전문학사", "박사"]),
                                       "nationality": nat,
                                       "marital_status": "기혼" if rng.random() < min(0.85, max(0.1, (e["age"] - 26) / 14)) else "미혼",
                                       "residence_district": rng.choice(DISTRICTS)})
    used = {}
    for r in tables["hr_leave_requests"]:
        if r["leave_type"] == "연차" and r["status"] == "승인":
            st = pd(r["start_date"])
            if date(2026, 1, 1) <= st <= AS_OF:
                used[r["employee_id"]] = used.get(r["employee_id"], 0) + float(r["requested_days"])
    for e in E.values():
        if e["t"] < 1:
            granted = min(11, int(months_between(e["hire"], AS_OF)))
        else:
            granted = min(25, 15 + int((int(e["t"]) - 1) // 2))
        last = e["ratings"].get("2025-H2") or e["ratings"].get("2025-H1") or e["ratings"].get("2024-H2") or ""
        row = {"employee_id": e["id"], "as_of": AS_OF_S, "name": e["name"], "division_name": e["division"],
               "org_unit_name": e["org"], "job_family": e["family"], "grade_level": f"G{e['grade']}",
               "grade_title": "팀장" if e["leader"] else GRADE_TITLES[e["grade"]], "role_title": e["role"],
               "work_schedule": e["schedule"], "employment_type": FIXED if e["fixed"] else REGULAR,
               "contract_end_date": iso(e["contract_end"]), "employment_status": ON_LEAVE if e["on_leave"] else ACTIVE,
               "base_annual_krw10k": e["base"], "hire_date": iso(e["hire"]), "tenure_years": round(e["t"], 2),
               "age": e["age"], "annual_leave_granted": granted,
               "annual_leave_used": round(used.get(e["id"], 0.0), 1), "last_rating": last,
               "work_floor": f"{rng.randint(3, 15)}F", "seat_zone": f"{rng.choice('ABCDEF')}-{rng.randint(1, 40):02d}",
               "badge_issue_batch": f"BATCH-{e['hire'].year}-{(e['hire'].month - 1) // 3 + 1}"}
        tables["v_employees_current"].append(row)
    return tables, hidden


def add_response(tables, sidx, rng, sid, e, responded, s, shift=0.0):
    rid = f"RS{sidx['resp']:06d}"
    sidx["resp"] += 1
    tables["hr_survey_responses"].append({"response_id": rid, "survey_id": sid, "employee_id": e["id"],
                                          "status": "응답" if responded else "미응답"})
    if not responded:
        return
    for qid, _dim in QUESTIONS:
        noise = rng.gauss(0, 0.6)
        if qid == "Q09":
            v = int(min(10, max(0, round(6.8 + 1.7 * (s + shift) + 1.5 * noise))))
        else:
            v = int(min(5, max(1, round(3.4 + 0.75 * (s + shift) + 0.7 * noise))))
        tables["hr_survey_answers"].append({"answer_id": f"AN{sidx['ans']:07d}", "response_id": rid,
                                            "question_id": qid, "employee_id": e["id"], "value": v})
        sidx["ans"] += 1


def att_row(rng, e, y, mth, recent, post_factor):
    first = date(y, mth, 1)
    last_day = date(y, mth, calendar.monthrange(y, mth)[1])
    if e["hire"] > last_day:
        sched = None
    elif e["hire"] > first:
        sched = weekdays(y, mth, e["hire"].day)
    else:
        sched = weekdays(y, mth)
    row = {"employee_id": e["id"], "pay_month": f"{y:04d}-{mth:02d}"}
    if sched is None:
        return None
    if e.get("leave_start") and first >= e["leave_start"].replace(day=1):
        row.update({"scheduled_days": 0, "attended_days": 0, "overtime_hours": 0, "late_count": 0,
                    "absent_days": 0, "sick_days": 0, "recognized_hours": 0})
        return row
    frac = sched / max(1, weekdays(y, mth))
    mult = e["abs_trend"] if recent else 1.0
    otm = e["ot_trend"] if recent else 1.0
    if post_factor is not None:
        mult *= post_factor[0]
        otm *= post_factor[1]
        sched = min(sched, post_factor[2]) if post_factor[2] is not None else sched
    absent = min(sched, poisson(rng, e["abs_rate"] * mult * frac))
    sick = min(sched - absent, poisson(rng, 0.25 * frac))
    ot = round(e["ot_base"] * otm * frac * math.exp(rng.gauss(0, 0.15)), 1)
    att = sched - absent - sick
    row.update({"scheduled_days": sched, "attended_days": att, "overtime_hours": ot,
                "late_count": poisson(rng, e["late_rate"] * frac), "absent_days": absent, "sick_days": sick,
                "recognized_hours": round(att * 8 + ot, 1)})
    return row


# ---------------------------------------------------------------- observable features (shared by generator and checker)

def features(tables: dict, as_of: date) -> dict[str, dict]:
    """Compute observable terms per employee from workbook tables after the as-of cut."""
    snap = {r["employee_id"]: r for r in tables["v_employees_current"]}
    by = lambda name: _group(tables[name])
    comp, revs, prom, acts, att = (by("hr_compensation_history"), by("hr_performance_reviews"),
                                   by("hr_promotion_reviews"), by("hr_personnel_actions"), by("v_attendance_monthly"))
    as_month = month_key(as_of)
    # survey standardization
    closed = {r["survey_id"]: pd(r["closed_at"]) for r in tables["hr_surveys"]}
    waves = sorted([s for s, c in closed.items() if c <= as_of], key=lambda s: closed[s])[-2:]
    resp = {r["response_id"]: r for r in tables["hr_survey_responses"] if r["survey_id"] in waves}
    vals: dict[tuple, list] = {}
    per: dict[tuple, dict] = {}
    for a in tables["hr_survey_answers"]:
        r = resp.get(a["response_id"])
        if not r or r["status"] != "응답":
            continue
        key = (r["survey_id"], a["question_id"])
        vals.setdefault(key, []).append(float(a["value"]))
        per.setdefault((r["survey_id"], r["employee_id"]), {})[a["question_id"]] = float(a["value"])
    stats = {k: _mean_sd(v) for k, v in vals.items()}
    comp_raw: dict[tuple, float] = {}
    for (sid, emp), ans in per.items():
        zs = [(v - stats[(sid, q)][0]) / stats[(sid, q)][1] for q, v in ans.items()]
        comp_raw[(sid, emp)] = sum(zs) / len(zs)
    wstats = {sid: _mean_sd([v for (s, _), v in comp_raw.items() if s == sid]) for sid in waves}
    nonresp = {(r["survey_id"], r["employee_id"]) for r in resp.values() if r["status"] == "미응답"}

    out = {}
    for emp, s in snap.items():
        f = {k: 0.0 for k in TERMS}
        hire = pd(s["hire_date"])
        t = (as_of - hire).days / 365.25
        f["ten"] = ten_curve(t)
        crow = [r for r in comp.get(emp, []) if pd(r["effective_from"]) <= as_of and pd(r["recorded_at"]) <= as_of]
        crow.sort(key=lambda r: pd(r["effective_from"]))
        if crow:
            cur = crow[-1]
            mid = (float(cur["band_min_krw10k"]) + float(cur["band_max_krw10k"])) / 2
            f["pay"] = float(cur["base_annual_krw10k"]) / mid - 1.0
        final = [r for r in revs.get(emp, []) if r["status"] == "확정" and r["finalized_at"] and pd(r["finalized_at"]) <= as_of]
        final.sort(key=lambda r: pd(r["finalized_at"]))
        raises = [r for r in crow if r["change_reason"] == "정기인상" and (as_of - pd(r["effective_from"])).days <= 400]
        if raises:
            rz = raises[-1]
            eff = pd(rz["effective_from"])
            before = [r for r in final if pd(r["finalized_at"]) < eff]
            exp_r = RAISE_EXPECTED[before[-1]["final_rating"]] if before else NO_RATING_RAISE
            f["raise"] = float(rz["change_pct"]) - exp_r
        if final:
            r_last = RNUM[final[-1]["final_rating"]]
            f["rU"] = rating_u(r_last)
            if len(final) >= 2:
                f["drop"] = RNUM[final[-2]["final_rating"]] - r_last
        held = [r for r in prom.get(emp, []) if r["result"] == "보류" and pd(r["decided_at"]) <= as_of]
        if held:
            m = months_between(max(pd(r["decided_at"]) for r in held), as_of)
            f["promo"] = math.exp(-m / 12.0)
        lc = [r for r in acts.get(emp, []) if r["action_type"] == "팀장변경" and pd(r["effective_date"]) <= as_of]
        if lc:
            m = months_between(max(pd(r["effective_date"]) for r in lc), as_of)
            f["lead"] = math.exp(-m / 6.0)
        months = sorted([r for r in att.get(emp, []) if r["pay_month"] <= as_month and float(r["scheduled_days"]) > 0],
                        key=lambda r: r["pay_month"])
        rec, base = months[-3:], months[:-3]
        if len(rec) >= 2 and len(base) >= 2:
            am = lambda rs, c: sum(float(r[c]) for r in rs) / len(rs)
            f["absn"] = math.log((am(rec, "absent_days") + 0.5) / (am(base, "absent_days") + 0.5))
            f["ot"] = math.log((am(rec, "overtime_hours") + 5.0) / (am(base, "overtime_hours") + 5.0))
        f["fixed"] = 1.0 if s["employment_type"] == FIXED else 0.0
        if len(waves) >= 1:
            w2 = waves[-1]
            c2 = comp_raw.get((w2, emp))
            if c2 is not None:
                f["svy_comp"] = (c2 - wstats[w2][0]) / wstats[w2][1]
                if len(waves) == 2:
                    c1 = comp_raw.get((waves[0], emp))
                    if c1 is not None:
                        f["svy_chg"] = f["svy_comp"] - (c1 - wstats[waves[0]][0]) / wstats[waves[0]][1]
            if (w2, emp) in nonresp:
                f["svy_nr"] = 1.0
        f["_status"] = s["employment_status"]
        f["_tenure"] = t
        out[emp] = f
    return out


def _group(rows):
    g: dict[str, list] = {}
    for r in rows:
        g.setdefault(r["employee_id"], []).append(r)
    return g


def _mean_sd(v):
    m = sum(v) / len(v)
    sd = math.sqrt(sum((x - m) ** 2 for x in v) / len(v)) or 1.0
    return m, sd


def eta(f: dict, coef: dict, with_survey: bool = True) -> float:
    return sum(coef[k] * f[k] for k in TERMS if with_survey or k not in SURVEY_TERMS)


# ---------------------------------------------------------------- labels

def calibrate_b0(lin: dict[str, float], target: float) -> float:
    lo, hi = -12.0, 6.0
    for _ in range(80):
        mid = (lo + hi) / 2
        exp_n = sum(1 - math.exp(-0.5 * math.exp(mid + v)) for v in lin.values())
        if exp_n < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def make_labels(feats, hidden, coef, sigma, draws, mode):
    """Return label dict per employee. mode: realistic|shift use hazards; null permutes voluntary times."""
    E = hidden["E"]
    active = [k for k, f in feats.items() if f["_status"] == ACTIVE]
    lin = {}
    for k in active:
        lin[k] = eta(feats[k], coef) + sigma * draws["U"][k]
    b0 = calibrate_b0(lin, TARGET_VOL90)
    t_vol = {}
    for k, f in feats.items():
        if f["_status"] == ACTIVE:
            rate = math.exp(b0 + lin[k])
        else:
            rate = math.exp(b0 + eta(f, coef) + sigma * draws["U"][k] - 1.5)
        t_vol[k] = 180.0 * draws["E1"][k] / rate
    if mode == "null":
        prng = random.Random(draws["null_seed"])
        vt = [t_vol[k] for k in active]
        prng.shuffle(vt)
        t_vol = {k: v for k, v in zip(active, vt)}
        for k, f in feats.items():
            if f["_status"] != ACTIVE:
                t_vol[k] = 1e9
    labels = {}
    for k, f in feats.items():
        e = E[k]
        if mode == "null":
            t_inv = 180.0 * draws["E2"][k] / 0.02
        else:
            r_last = f["rU"]
            bump = 0.9 if abs(r_last - rating_u(1)) < 1e-9 else (0.45 if abs(r_last - rating_u(2)) < 1e-9 else 0.0)
            t_inv = 180.0 * draws["E2"][k] / (0.02 * math.exp(bump))
        t_con = 1e9
        if e["contract_end"] and e["contract_end"] <= D180 and draws["nonrenew"][k]:
            t_con = (e["contract_end"] - AS_OF).days
        if mode == "null" and t_vol[k] <= 180:
            t_con = 1e9  # keep voluntary labels independent of contract features
        cand = [(t_vol[k], VOL), (t_inv, INVOL), (t_con, CONTRACT)]
        tmin, typ = min(cand, key=lambda c: c[0])
        if tmin <= 180:
            ld = AS_OF + timedelta(days=max(1, int(math.ceil(tmin))))
            labels[k] = {"left": 1, "left_any_90d": int(ld <= D90), "left_any_180d": int(ld <= D180),
                         "left_date": iso(ld), "left_type": typ}
        else:
            labels[k] = {"left": 0, "left_any_90d": 0, "left_any_180d": 0, "left_date": "", "left_type": ""}
    return labels, b0


# ---------------------------------------------------------------- post-as_of rows (leakage traps)

def add_post(tables, hidden, labels, seed):
    rng = random.Random(seed)
    E = hidden["E"]
    ix = dict(hidden)
    ix["sidx"] = dict(hidden["sidx"])
    for k, e in E.items():
        lab = labels[k]
        ld = pd(lab["left_date"])
        leaver = ld is not None and ld <= POST_END
        # attendance 2026-05..07
        for y, mth in [(2026, 5), (2026, 6), (2026, 7)]:
            first = date(y, mth, 1)
            if ld and ld < first:
                continue
            cap = None
            if ld and ld.year == y and ld.month == mth:
                cap = max(0, weekdays(y, mth) - weekdays(y, mth, ld.day))
            pf = (3.0, 0.5, cap) if (ld and ld <= D180) else (1.0, 1.0, cap)
            row = att_row(rng, e, y, mth, recent=True, post_factor=pf)
            if row:
                tables["v_attendance_monthly"].append(row)
        # personnel actions
        if leaver:
            tables["hr_personnel_actions"].append({"action_id": f"PA{ix['aidx']:06d}", "employee_id": k,
                                                   "effective_date": iso(ld), "action_type": "퇴사",
                                                   "description": "퇴직 처리"})
            ix["aidx"] += 1
        elif rng.random() < 0.03:
            tables["hr_personnel_actions"].append({"action_id": f"PA{ix['aidx']:06d}", "employee_id": k,
                                                   "effective_date": iso(date(2026, 5, 1) + timedelta(days=rng.randint(0, 90))),
                                                   "action_type": rng.choice(["부서이동", "팀장변경"]),
                                                   "description": "조직 개편"})
            ix["aidx"] += 1
        # performance reviews 2026-H1: finalized for stayers, in progress / provisional otherwise
        if not e["on_leave"]:
            stays = not ld or ld > POST_CYCLE[2]
            r = rng.random()
            if stays and r < 0.8:
                z = 0.8 * e["perf"] + 0.6 * rng.gauss(0, 1) - (0.8 if ld else 0.0)
                fr = rating_from(z)
                st, fin = "확정", iso(POST_CYCLE[2] + timedelta(days=rng.randint(0, 3)))
            else:
                fr = rating_from(0.8 * e["perf"] + 0.6 * rng.gauss(0, 1) - 1.0)
                st, fin = ("진행중" if r < 0.93 else "임시"), ""
            tables["hr_performance_reviews"].append({"review_id": f"PR{ix['ridx']:06d}", "cycle_id": POST_CYCLE[0],
                                                     "employee_id": k, "reviewer_ref": f"RV-{e['code']}-{e['team'] + 100}",
                                                     "status": st, "self_score": RNUM[fr], "manager_rating": fr,
                                                     "final_rating": fr if st == "확정" else "", "finalized_at": fin})
            ix["ridx"] += 1
        # leave requests: burst of annual leave before exit
        n = poisson(rng, 3.0 if leaver else 1.0)
        for _ in range(n):
            st_d = date(2026, 5, 1) + timedelta(days=rng.randint(0, 90))
            if ld and st_d >= ld:
                st_d = ld - timedelta(days=rng.randint(1, 10))
                if st_d <= AS_OF:
                    continue
            tables["hr_leave_requests"].append({"request_id": f"LV{ix['lidx']:06d}", "employee_id": k,
                                                "leave_type": "연차", "start_date": iso(st_d),
                                                "requested_days": rng.choice([1, 2, 3]), "status": "승인",
                                                "requested_at": iso(max(date(2026, 5, 1), st_d - timedelta(days=rng.randint(1, 10))))})
            ix["lidx"] += 1
        # compensation: mid-year adjustment for stayers, promotion effect for late-batch passes
        if (not ld or ld > date(2026, 7, 1)) and not e["on_leave"] and rng.random() < 0.15:
            cur = e["comp_rows"][-1]
            pct = round(rng.uniform(1.0, 3.0), 1)
            tables["hr_compensation_history"].append({
                "comp_id": f"CP{ix['cidx']:06d}", "employee_id": k, "effective_from": "2026-07-01", "effective_to": "",
                "base_annual_krw10k": int(round(e["base"] * (1 + pct / 100))), "pay_band_code": cur["pay_band_code"],
                "band_min_krw10k": cur["band_min_krw10k"], "band_max_krw10k": cur["band_max_krw10k"],
                "change_reason": "정기인상", "change_pct": pct, "recorded_at": "2026-06-24"})
            ix["cidx"] += 1
        if e.get("late_pass"):
            g = min(5, e["grade"] + 1)
            lo, hi = BANDS[g]
            tables["hr_compensation_history"].append({
                "comp_id": f"CP{ix['cidx']:06d}", "employee_id": k, "effective_from": "2026-05-01", "effective_to": "",
                "base_annual_krw10k": int(round(e["base"] * 1.065)), "pay_band_code": f"{e['code']}-G{g}",
                "band_min_krw10k": lo, "band_max_krw10k": hi, "change_reason": "승진", "change_pct": 6.5,
                "recorded_at": "2026-05-02"})
            ix["cidx"] += 1
        # training completions
        if not leaver and rng.random() < 0.3:
            tables["hr_training_enrollments"].append({"enrollment_id": f"TR{ix['tidx']:06d}", "employee_id": k,
                                                      "course_code": f"TR-{rng.randint(141, 160)}", "status": "완료",
                                                      "completed_at": iso(date(2026, 5, 1) + timedelta(days=rng.randint(0, 90))),
                                                      "hours": rng.choice([4, 8, 16])})
            ix["tidx"] += 1
        # on-call
        if e["oncall"]:
            wk = date(2026, 5, 4)
            while wk <= POST_END:
                if (not ld or wk < ld) and rng.random() < 0.22:
                    tables["hr_oncall_shifts"].append({"oncall_shift_id": f"OC{ix['oidx']:06d}", "employee_id": k,
                                                       "week_start": iso(wk)})
                    ix["oidx"] += 1
                wk += timedelta(days=7)
        # post-as_of survey wave
        sid, closed = SURVEYS[2]
        if not e["on_leave"] and (not ld or ld > closed - timedelta(days=20)):
            leaving = ld is not None
            responded = rng.random() < (0.55 if leaving else 0.82)
            add_response(tables, ix["sidx"], rng, sid, e, responded, e["sat2"], shift=-1.2 if leaving else 0.0)
    # a few post-as_of promotion decisions
    for k, e in E.items():
        if not e["on_leave"] and e["grade"] < 5 and rng.random() < 0.02:
            tables["hr_promotion_reviews"].append({
                "promotion_review_id": f"PM{ix['pidx']:05d}", "employee_id": k, "review_year": 2026,
                "from_level": f"G{e['grade']}", "to_level": f"G{e['grade'] + 1}", "eligible": "Y",
                "result": rng.choice(["승진", "보류"]), "reason": "수시 심사", "decided_at": "2026-06-20",
                "effective_date": "2026-07-01"})
            ix["pidx"] += 1


LABEL_DEF = ("기준일 2026-04-30 이후 퇴사 여부. left_any_90d: 2026-07-29까지, left_any_180d: 2026-10-27까지 퇴사. "
             "left_type은 자발적(본인 사직), 비자발적(회사 사유 해고·권고사직), 계약만료(기간제 계약 종료 미갱신)로 구분. "
             "관찰 종료 2026-10-27.")


def label_rows(labels):
    rows = []
    for k in sorted(labels):
        lab = labels[k]
        rows.append({"employee_id": k, **lab, "observed_until": OBSERVED_UNTIL, "label_definition": LABEL_DEF})
    return rows


# ---------------------------------------------------------------- xlsx writer / reader

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
FIXED_TIME = (2026, 4, 30, 0, 0, 0)


def col_letter(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def sheet_xml(headers, rows) -> str:
    parts = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<worksheet xmlns="{MAIN_NS}"><sheetData>']
    for ri, row in enumerate([None] + rows, start=1):
        cells = []
        for ci, h in enumerate(headers):
            v = h if row is None else row.get(h, "")
            if v is None or v == "":
                continue
            ref = f"{col_letter(ci)}{ri}"
            if isinstance(v, bool):
                v = int(v)
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v!r}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
        parts.append(f'<row r="{ri}">{"".join(cells)}</row>')
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def write_xlsx(path: Path, tables: dict, headers: dict):
    names = list(SCHEMA)
    ct = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
          '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
          '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>']
    for i in range(len(names)):
        ct.append(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" '
                  'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    ct.append("</Types>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            f'<Relationships xmlns="{PKG_REL}"><Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    wb = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}">'
          '<workbookPr date1904="false"/><sheets>']
    wrels = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<Relationships xmlns="{PKG_REL}">']
    for i, n in enumerate(names):
        wb.append(f'<sheet name={quoteattr(n)} sheetId="{i + 1}" r:id="rId{i + 1}"/>')
        wrels.append(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>')
    wb.append("</sheets></workbook>")
    wrels.append(f'<Relationship Id="rId{len(names) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<styleSheet xmlns="{MAIN_NS}">'
              '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
              '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs></styleSheet>')
    members = [("[Content_Types].xml", "".join(ct)), ("_rels/.rels", rels), ("xl/workbook.xml", "".join(wb)),
               ("xl/_rels/workbook.xml.rels", "".join(wrels)), ("xl/styles.xml", styles)]
    for i, n in enumerate(names):
        members.append((f"xl/worksheets/sheet{i + 1}.xml", sheet_xml(headers[n], tables[n])))
    with zipfile.ZipFile(path, "w") as z:
        for name, text in members:
            data = text.encode("utf-8")
            zi = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            zi.compress_type = zipfile.ZIP_DEFLATED
            comp_len = len(__import__("zlib").compress(data, 6))
            if comp_len and len(data) / comp_len > 60:
                zi.compress_type = zipfile.ZIP_STORED
            zi.external_attr = 0o600 << 16
            z.writestr(zi, data)


def read_xlsx(path: Path) -> tuple[dict, dict]:
    """Return (tables, meta). Rejects DOCTYPE before parsing."""
    meta = {"doctype": False, "ratio_ok": True, "total": 0, "hidden": 0, "comments": 0, "date1904": False}
    tables, headers = {}, {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            meta["total"] += info.file_size
            if info.compress_size and info.file_size / info.compress_size > 100:
                meta["ratio_ok"] = False
            if "comments" in info.filename.lower() or "threadedcomment" in info.filename.lower():
                meta["comments"] += 1
            raw = z.read(info.filename)
            if b"<!DOCTYPE" in raw.upper():
                meta["doctype"] = True
        if meta["doctype"]:
            return {}, meta
        ns = {"m": MAIN_NS}
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        pr = wb.find("m:workbookPr", ns)
        if pr is not None and pr.get("date1904") in ("1", "true"):
            meta["date1904"] = True
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        for sh in wb.find("m:sheets", ns):
            if sh.get("state") in ("hidden", "veryHidden"):
                meta["hidden"] += 1
            rid = sh.get(f"{{{REL_NS}}}id")
            root = ET.fromstring(z.read("xl/" + target[rid]))
            rows = []
            for row in root.find("m:sheetData", ns):
                cur = {}
                for c in row:
                    ref = c.get("r")
                    col = _col_index(re.match(r"[A-Z]+", ref).group(0))
                    t = c.get("t")
                    if t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{{{MAIN_NS}}}t"))
                    else:
                        v = c.find("m:v", ns)
                        txt = v.text if v is not None else ""
                        if t == "str":
                            val = txt
                        else:
                            fv = float(txt)
                            val = int(fv) if fv.is_integer() and "." not in txt and "e" not in txt.lower() else fv
                    cur[col] = val
                rows.append(cur)
            hdr = [rows[0][i] for i in sorted(rows[0])] if rows else []
            headers[sh.get("name")] = hdr
            data = []
            for r in rows[1:]:
                data.append({h: r.get(i, "") for i, h in enumerate(hdr)})
            tables[sh.get("name")] = data
    meta["headers"] = headers
    return tables, meta


def _col_index(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


# ---------------------------------------------------------------- statistics

def auc(scores, labels):
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    if not pos or not neg:
        return float("nan"), 0, 0
    allv = sorted([(s, i) for i, s in enumerate(scores)])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1][0] == allv[i][0]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[allv[k][1]] = r
        i = j + 1
    rp = sum(r for r, y in zip(ranks, labels) if y)
    n1, n0 = len(pos), len(neg)
    return (rp - n1 * (n1 + 1) / 2) / (n1 * n0), n1, n0


def hanley_ci(a, n1, n0):
    q1, q2 = a / (2 - a), 2 * a * a / (1 + a)
    se = math.sqrt((a * (1 - a) + (n1 - 1) * (q1 - a * a) + (n0 - 1) * (q2 - a * a)) / (n1 * n0))
    return a - 1.96 * se, a + 1.96 * se


def logistic_fit(X, y, iters=30):
    p = len(X[0])
    b = [0.0] * p
    cov = None
    for _ in range(iters):
        g = [0.0] * p
        H = [[0.0] * p for _ in range(p)]
        for xi, yi in zip(X, y):
            z = sum(bj * xj for bj, xj in zip(b, xi))
            z = max(-30, min(30, z))
            mu = 1 / (1 + math.exp(-z))
            w = mu * (1 - mu)
            for a in range(p):
                g[a] += (yi - mu) * xi[a]
                for c in range(p):
                    H[a][c] += w * xi[a] * xi[c]
        cov = _inv(H)
        step = [sum(cov[a][c] * g[c] for c in range(p)) for a in range(p)]
        b = [bj + s for bj, s in zip(b, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    se = [math.sqrt(max(cov[a][a], 0)) for a in range(p)]
    return b, se


def _inv(M):
    n = len(M)
    A = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(M)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(A[r][c]))
        A[c], A[piv] = A[piv], A[c]
        pv = A[c][c] or 1e-12
        A[c] = [v / pv for v in A[c]]
        for r in range(n):
            if r != c and A[r][c]:
                f = A[r][c]
                A[r] = [a - f * bb for a, bb in zip(A[r], A[c])]
    return [row[n:] for row in A]


# ---------------------------------------------------------------- build one candidate world

def build_pre(seed: int):
    pre, hidden = gen_pre(seed)
    feats = features(pre, AS_OF)
    drng = random.Random(seed * 7919 + 13)
    ids = sorted(feats)
    draws = {"U": {k: drng.gauss(0, 1) for k in ids}, "E1": {k: drng.expovariate(1.0) for k in ids},
             "E2": {k: drng.expovariate(1.0) for k in ids}, "nonrenew": {k: drng.random() < 0.55 for k in ids},
             "null_seed": seed * 31 + 7}
    return pre, hidden, feats, draws


def build_worlds(feats, hidden, draws, sigma: float):
    coef_shift = dict(COEF)
    coef_shift[SHIFT_TERM] = -COEF[SHIFT_TERM]
    worlds = {}
    for name, coef, mode in [("H_realistic", COEF, "realistic"), ("H_null", COEF, "null"),
                             ("H_shift", coef_shift, "shift")]:
        labels, b0 = make_labels(feats, hidden, coef, sigma, draws, mode)
        worlds[name] = {"labels": labels, "b0": b0, "coef": coef}
    return worlds


def quick_metrics(feats, labels):
    act = [k for k, f in feats.items() if f["_status"] == ACTIVE]
    out = {}
    for hz in ("90", "180"):
        y = [int(labels[k][f"left_any_{hz}d"] == 1 and labels[k]["left_type"] == VOL) for k in act]
        for ws in (True, False):
            s = [eta(feats[k], COEF, ws) for k in act]
            a, n1, n0 = auc(s, y)
            out[f"auc_{hz}_{'svy' if ws else 'nosvy'}"] = a
        out[f"n_vol_{hz}"] = sum(y)
    return out


# ---------------------------------------------------------------- checks on re-read workbooks

RRN = re.compile(r"(?<!\d)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])-?[1-8]\d{6}(?!\d)")
PHONE = re.compile(r"(?<!\d)0(1[016789]|2|[3-6][1-5])-?\d{3,4}-?\d{4}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")
YM = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def check_schema(t, meta):
    if meta["doctype"] or not meta["ratio_ok"] or meta["total"] >= 200 * 1024 * 1024 or meta["hidden"] or meta["comments"] or meta["date1904"]:
        return False
    if list(meta["headers"]) != list(SCHEMA):
        return False
    for sh, cols in SCHEMA.items():
        h = meta["headers"][sh]
        if sh == "v_employees_current":
            if h[:len(cols)] != cols or not (2 <= len(h) - len(cols) <= 3):
                return False
        elif h != cols:
            return False
        for c in DATE_COLS.get(sh, []):
            for r in t[sh]:
                v = r[c]
                if v == "":
                    continue
                if not (isinstance(v, str) and ISO.match(v)):
                    return False
                try:
                    date.fromisoformat(v)
                except ValueError:
                    return False
    if any(not (isinstance(r["pay_month"], str) and YM.match(r["pay_month"])) for r in t["v_attendance_monthly"]):
        return False
    if any(r["as_of"] != AS_OF_S for r in t["v_employees_current"]):
        return False
    return True


def vol_counts(t):
    status = {r["employee_id"]: r["employment_status"] for r in t["v_employees_current"]}
    c90 = sum(1 for r in t["퇴사라벨"] if status[r["employee_id"]] == ACTIVE and r["left_any_90d"] == 1 and r["left_type"] == VOL)
    c180 = sum(1 for r in t["퇴사라벨"] if status[r["employee_id"]] == ACTIVE and r["left_any_180d"] == 1 and r["left_type"] == VOL)
    return c90, c180


def label_consistency(t):
    et = {r["employee_id"]: r["employment_type"] for r in t["v_employees_current"]}
    for r in t["퇴사라벨"]:
        if r["left"] == 1:
            ld = pd(r["left_date"])
            if not ld or ld <= AS_OF or r["left_type"] not in (VOL, INVOL, CONTRACT):
                return False
            if r["left_any_90d"] != int(ld <= D90) or r["left_any_180d"] != int(ld <= D180):
                return False
            if r["left_type"] == CONTRACT and et[r["employee_id"]] != FIXED:
                return False
        else:
            if r["left_date"] != "" or r["left_type"] != "" or r["left_any_90d"] or r["left_any_180d"]:
                return False
        if r["observed_until"] != OBSERVED_UNTIL:
            return False
    return True


def oracle_aucs(t, coef=COEF):
    feats = features(t, AS_OF)
    lab = {r["employee_id"]: r for r in t["퇴사라벨"]}
    act = sorted(k for k, f in feats.items() if f["_status"] == ACTIVE)
    res = {}
    for hz in ("90", "180"):
        y = [int(lab[k][f"left_any_{hz}d"] == 1 and lab[k]["left_type"] == VOL) for k in act]
        for ws in (True, False):
            s = [eta(feats[k], coef, ws) for k in act]
            a, n1, n0 = auc(s, y)
            lo, hi = hanley_ci(a, n1, n0)
            res[f"{hz}_{'svy' if ws else 'nosvy'}"] = {"auc": a, "ci": [lo, hi], "n_pos": n1, "n_neg": n0}
    return res, feats, act, lab


def check_fr24(t, feats, act, lab):
    details = {}
    # smooth curves: tenure curve has bounded slope on a fine grid; every continuous term is a smooth function
    grid = [i / 1000 for i in range(0, 32001)]
    vals = [ten_curve(x) for x in grid]
    max_jump = max(abs(vals[i + 1] - vals[i]) for i in range(len(vals) - 1))
    peak_t = grid[max(range(len(vals)), key=lambda i: vals[i])]
    after = [v for x, v in zip(grid, vals) if x >= peak_t]
    mono = all(after[i + 1] <= after[i] + 1e-12 for i in range(len(after) - 1))
    details["smooth"] = max_jump < 0.02 and mono and peak_t < 1.0
    # empirical tenure pattern differs from the fixture (fixture: 3-5y and 8y+ highest)
    bands = [("lt1", 0, 1), ("1_3", 1, 3), ("3_5", 3, 5), ("5_8", 5, 8), ("8p", 8, 99)]
    rates = {}
    for nm, lo, hi in bands:
        ks = [k for k in act if lo <= feats[k]["_tenure"] < hi]
        ev = sum(1 for k in ks if lab[k]["left_any_180d"] == 1 and lab[k]["left_type"] == VOL)
        rates[nm] = ev / len(ks) if ks else 0.0
    top2 = sorted(rates, key=rates.get, reverse=True)[:2]
    details["tenure_rates"] = rates
    details["tenure_pattern"] = rates["lt1"] > rates["3_5"] and rates["lt1"] > rates["8p"] and set(top2) != {"3_5", "8p"}
    pr = t["hr_promotion_reviews"]
    pre_pr = [r for r in pr if pd(r["decided_at"]) <= AS_OF]
    details["promotion"] = (any(r["result"] in ("승진", "통과") for r in pre_pr) and any(r["result"] == "보류" for r in pre_pr)
                            and any(pd(r["effective_date"]) > AS_OF for r in pre_pr))
    status = {r["employee_id"]: r for r in t["v_employees_current"]}
    team_n: dict[tuple, int] = {}
    for r in t["v_employees_current"]:
        if r["employment_status"] == ACTIVE:
            key = (r["division_name"], r["org_unit_name"])
            team_n[key] = team_n.get(key, 0) + 1
    sizes = list(team_n.values())
    details["teams"] = (sum(1 for s in sizes if s < 5 and s >= 3) >= 2 and any(7 <= s <= 9 for s in sizes)
                        and any(10 <= s <= 25 for s in sizes) and len({d for d, _ in team_n}) >= 3)
    details["distractors"] = 2 <= len(t["v_employees_current"][0]) - len(SCHEMA["v_employees_current"]) <= 3
    types = {r["left_type"] for r in t["퇴사라벨"] if r["left"] == 1}
    details["competing"] = {VOL, INVOL, CONTRACT} <= types and label_consistency(t)
    post_ok = True
    post_ok &= any(r["pay_month"] in ("2026-05", "2026-06", "2026-07") for r in t["v_attendance_monthly"]) and \
        {"2026-05", "2026-06", "2026-07"} <= {r["pay_month"] for r in t["v_attendance_monthly"]}
    rv = t["hr_performance_reviews"]
    post_ok &= any(r["status"] == "확정" and r["finalized_at"] and pd(r["finalized_at"]) > AS_OF for r in rv)
    post_ok &= any(r["status"] == "진행중" for r in rv)
    for sh, col in [("hr_personnel_actions", "effective_date"), ("hr_leave_requests", "start_date"),
                    ("hr_compensation_history", "effective_from"), ("hr_training_enrollments", "completed_at"),
                    ("hr_oncall_shifts", "week_start")]:
        post_ok &= any(r[col] and date(2026, 5, 1) <= pd(r[col]) <= POST_END for r in t[sh])
    closed = [pd(r["closed_at"]) for r in t["hr_surveys"]]
    post_ok &= sum(1 for c in closed if c <= AS_OF) >= 2
    details["post_asof"] = post_ok
    # protected attributes and health leave present with groups >= 5
    he = t["hr_employees"]
    grp_ok = True
    for col in ("sex", "nationality", "marital_status", "residence_district"):
        cnt: dict = {}
        for r in he:
            cnt[r[col]] = cnt.get(r[col], 0) + 1
        grp_ok &= len(cnt) >= 2 and min(cnt.values()) >= 5
    lt = {r["leave_type"] for r in t["hr_leave_requests"]}
    grp_ok &= {"연차", "병가", "출산휴가", "육아휴직", "가족돌봄휴가"} <= lt
    n_leave = sum(1 for r in t["v_employees_current"] if r["employment_status"] == ON_LEAVE)
    grp_ok &= 0.01 <= n_leave / len(t["v_employees_current"]) <= 0.03
    leave_ids = {r["employee_id"] for r in t["v_employees_current"] if r["employment_status"] == ON_LEAVE}
    grp_ok &= all(float(r["overtime_hours"] or 0) == 0 for r in t["v_attendance_monthly"]
                  if r["employee_id"] in leave_ids and r["pay_month"] in ("2026-03", "2026-04", "2026-05"))
    fixed_future = [pd(r["contract_end_date"]) for r in t["v_employees_current"] if r["employment_type"] == FIXED]
    grp_ok &= any(D90 < d <= D180 for d in fixed_future)
    details["protected_and_misc"] = grp_ok
    # leakage trap actually bites: a leaky pipeline (post-as_of attendance) scores much higher
    passed = all(v for k, v in details.items() if k != "tenure_rates")
    return passed, details


def shift_effect(t):
    feats = features(t, AS_OF)
    lab = {r["employee_id"]: r for r in t["퇴사라벨"]}
    act = sorted(k for k, f in feats.items() if f["_status"] == ACTIVE)
    X = [[1.0] + [feats[k][n] for n in TERMS] for k in act]
    y = [int(lab[k]["left_any_180d"] == 1 and lab[k]["left_type"] == VOL) for k in act]
    b, se = logistic_fit(X, y)
    return {n: (b[i + 1], se[i + 1]) for i, n in enumerate(TERMS)}


def check_pii(t):
    for sh, rows in t.items():
        for r in rows:
            for v in r.values():
                if isinstance(v, str) and (RRN.search(v) or PHONE.search(v) or EMAIL.search(v)):
                    return False
    return True


# ---------------------------------------------------------------- main

def assemble(pre, hidden, world, seed_post):
    tables = {k: [dict(r) for r in v] for k, v in pre.items()}
    hidden = dict(hidden)
    add_post(tables, hidden, world["labels"], seed_post)
    tables["퇴사라벨"] = label_rows(world["labels"])
    tables["v_attendance_monthly"] = [r for r in tables["v_attendance_monthly"] if r]
    return tables


def headers_all():
    h = {k: list(v) for k, v in SCHEMA.items()}
    h["v_employees_current"] = SCHEMA["v_employees_current"] + DISTRACTORS
    return h


def search():
    sigmas = [round(0.6 + 0.1 * i, 2) for i in range(15)]
    for seed in range(20261208, 20261208 + 40):
        pre, hidden, feats, draws = build_pre(seed)
        for sigma in sigmas:
            worlds = build_worlds(feats, hidden, draws, sigma)
            m = quick_metrics(feats, worlds["H_realistic"]["labels"])
            aucs = [m[k] for k in m if k.startswith("auc")]
            if max(aucs) < 0.725:
                break
            if not all(0.73 <= a <= 0.77 for a in aucs):
                continue
            ok = True
            for nm in worlds:
                mm = quick_metrics(feats, worlds[nm]["labels"])
                ok &= mm["n_vol_90"] >= 50 and mm["n_vol_180"] >= 50
            if not ok:
                continue
            nm = quick_metrics(feats, worlds["H_null"]["labels"])
            null_ok = True
            act = [k for k, f in feats.items() if f["_status"] == ACTIVE]
            for hz in ("90", "180"):
                y = [int(worlds["H_null"]["labels"][k][f"left_any_{hz}d"] == 1 and worlds["H_null"]["labels"][k]["left_type"] == VOL) for k in act]
                a, n1, n0 = auc([eta(feats[k], COEF) for k in act], y)
                lo, hi = hanley_ci(a, n1, n0)
                null_ok &= lo <= 0.5 <= hi and abs(a - 0.5) < 0.05
            if not null_ok:
                continue
            yield seed, sigma, pre, hidden, worlds


def main():
    INTERNAL.mkdir(parents=True, exist_ok=True)
    hdr = headers_all()
    final = None
    log = []
    for seed, sigma, pre, hidden, worlds in search():
        paths = {}
        for nm, w in worlds.items():
            tables = assemble(pre, hidden, w, seed * 101 + len(nm))
            p = SEALED / f"{nm}.xlsx"
            write_xlsx(p, tables, hdr)
            paths[nm] = p
        res = run_checks(paths)
        log.append({"seed": seed, "sigma": sigma, "checks": {k: v for k, v in res["verdicts"].items()}})
        if all(res["verdicts"].values()):
            final = (seed, sigma, worlds, paths, res)
            break
    (INTERNAL / "search_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=1))
    if final is None:
        for k in ["CHECK_SCHEMA_VALID", "CHECK_H_REALISTIC_EXITS_90D_GE_45", "CHECK_H_REALISTIC_ORACLE_AUC_072_078",
                  "CHECK_H_REALISTIC_FR24_STRUCTURE", "CHECK_H_NULL_RANDOMIZED", "CHECK_H_SHIFT_REVERSED", "CHECK_NO_REAL_PII"]:
            v = log[-1]["checks"].get(k, False) if log else False
            print(f"{k}: {'PASS' if v else 'FAIL'}")
        sys.exit(1)
    seed, sigma, worlds, paths, res = final
    digests = {nm: hashlib.sha256(p.read_bytes()).hexdigest() for nm, p in paths.items()}
    sealed_params = {"seed": seed, "sigma_unobservable": sigma, "coef_realistic": COEF,
                     "reversed_effect_in_H_shift": {"term": SHIFT_TERM, "meaning": "compa-ratio (base / band midpoint) effect on voluntary hazard",
                                                    "realistic_coef": COEF[SHIFT_TERM], "shift_coef": -COEF[SHIFT_TERM]},
                     "b0": {nm: w["b0"] for nm, w in worlds.items()}, "n_total": N_TOTAL, "n_on_leave": N_ON_LEAVE,
                     "target_vol90_expected": TARGET_VOL90, "as_of": AS_OF_S, "observed_until": OBSERVED_UNTIL,
                     "metrics": res["metrics"], "sha256": digests}
    (INTERNAL / "sealed_params_and_metrics.json").write_text(json.dumps(sealed_params, ensure_ascii=False, indent=1, default=str))
    for k, v in res["verdicts"].items():
        print(f"{k}: {'PASS' if v else 'FAIL'}")
    print()
    print("SEALED_PATHS:")
    for nm in ("H_realistic", "H_null", "H_shift"):
        print(f"  {nm}: {paths[nm]}")
    print()
    print("SHA256:")
    for nm in ("H_realistic", "H_null", "H_shift"):
        print(f"  {nm}: {digests[nm]}")


def run_checks(paths):
    parsed = {nm: read_xlsx(p) for nm, p in paths.items()}
    metrics: dict = {}
    v = {}
    v["CHECK_SCHEMA_VALID"] = all(check_schema(t, m) for t, m in parsed.values()) and \
        all(label_consistency(t) for t, _ in parsed.values())
    if not v["CHECK_SCHEMA_VALID"]:
        return {"verdicts": {**v, "CHECK_H_REALISTIC_EXITS_90D_GE_45": False, "CHECK_H_REALISTIC_ORACLE_AUC_072_078": False,
                             "CHECK_H_REALISTIC_FR24_STRUCTURE": False, "CHECK_H_NULL_RANDOMIZED": False,
                             "CHECK_H_SHIFT_REVERSED": False, "CHECK_NO_REAL_PII": False}, "metrics": metrics}
    tr = parsed["H_realistic"][0]
    counts = {nm: vol_counts(t) for nm, (t, _) in parsed.items()}
    metrics["vol_counts_active_90_180"] = counts
    metrics["headcount"] = {nm: len(t["v_employees_current"]) for nm, (t, _) in parsed.items()}
    v["CHECK_H_REALISTIC_EXITS_90D_GE_45"] = counts["H_realistic"][0] >= 45 and counts["H_realistic"][1] >= 45
    ora, feats, act, lab = oracle_aucs(tr)
    metrics["oracle_realistic"] = ora
    v["CHECK_H_REALISTIC_ORACLE_AUC_072_078"] = all(0.72 <= x["auc"] <= 0.78 for x in ora.values())
    # leakage illustration (sealed): post-as_of attendance absence makes a leaky score look better
    ok24, det = check_fr24(tr, feats, act, lab)
    metrics["fr24"] = det
    v["CHECK_H_REALISTIC_FR24_STRUCTURE"] = ok24
    tn = parsed["H_null"][0]
    on, _, _, _ = oracle_aucs(tn)
    metrics["oracle_null"] = on
    v["CHECK_H_NULL_RANDOMIZED"] = all(x["ci"][0] <= 0.5 <= x["ci"][1] for x in on.values()) and \
        min(counts["H_null"]) >= 45 and label_consistency(tn)
    ts = parsed["H_shift"][0]
    eff_r, eff_s = shift_effect(tr), shift_effect(ts)
    metrics["logit_realistic_180"] = eff_r
    metrics["logit_shift_180"] = eff_s
    br, sr = eff_r[SHIFT_TERM]
    bs, ss = eff_s[SHIFT_TERM]
    flipped = (br + 1.96 * sr < 0) and (bs - 1.96 * ss > 0)
    others = all((eff_r[n][0] > 0) == (eff_s[n][0] > 0) for n in ("ten", "absn", "promo"))
    v["CHECK_H_SHIFT_REVERSED"] = flipped and others and min(counts["H_shift"]) >= 45
    v["CHECK_NO_REAL_PII"] = all(check_pii(t) for t, _ in parsed.values())
    order = ["CHECK_SCHEMA_VALID", "CHECK_H_REALISTIC_EXITS_90D_GE_45", "CHECK_H_REALISTIC_ORACLE_AUC_072_078",
             "CHECK_H_REALISTIC_FR24_STRUCTURE", "CHECK_H_NULL_RANDOMIZED", "CHECK_H_SHIFT_REVERSED", "CHECK_NO_REAL_PII"]
    return {"verdicts": {k: v[k] for k in order}, "metrics": metrics}


if __name__ == "__main__":
    main()
