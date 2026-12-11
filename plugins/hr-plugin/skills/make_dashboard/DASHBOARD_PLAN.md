# make_dashboard plan

| Item | Value |
|---|---|
| Status | Built on 2026-12-10 with skill-creator. Section 16 lists where the build differs from this plan |
| Skill folder | `plugins/hr-plugin/skills/make_dashboard/`; built at `plugins/hr-plugin/make_dashboard/` and moved on 2026-12-10. Skill name `make-dashboard` |
| Depends on | analyze-hr-attrition-risk run folder `<output root>/<stem>/` (`../../SPEC.md`, section 11.4) |
| Implementation | New. The v0.1.0 `make_dashboard` in the other clone is not reused |
| Last updated | 2026-12-10 |

Contents: 1 Goal · 2 Decisions · 3 Users and flow · 4 Screen layout · 5 Visual design · 6 Data contract · 7 Local notes · 8 Missing data · 9 hr-risk changes · 10 Privacy checks · 11 Exit codes · 12 Package layout · 13 Evaluations · 14 Implementation plan · 15 Open items · 16 Build record

---

## 1. Goal

After the monthly hr-risk run, the HR specialist turns its result into two
offline HTML files that open in a browser with a double-click:

| File | Location | Who sees it | Holds |
|---|---|---|---|
| `dashboard.html` | `<run folder>/private/` | The HR specialist only | Names and employee numbers, per-employee rows, local notes |
| `dashboard_share.html` | `<run folder>/result/` | Reports and sharing | Team-level panels only; no per-employee rows, no notes, no identifiers |

The dashboard shows what hr-risk already decided. It computes no score, grade,
or rate of its own.

### Non-goals

- No new factor, weight, or threshold. Changing the score is hr-risk's job.
- No probability. The score is a rank (hr-risk ground rule 6).
- No team-lead version, and no action plan for one named person.
- No server, no network, no external library or font.

---

## 2. Decisions

| ID | Topic | Decision | Reason |
|---|---|---|---|
| DB-01 | Who builds the named dashboard | A local script joins the original workbook and `private/id_map.csv` and writes `private/dashboard.html`. Claude never opens that file, the workbook, or `private/` | Keeps the hr-risk boundary: only scripts read identifiers (hr-risk ground rule 1, D-05, D-07). Question 1, answer A |
| DB-02 | Per-employee indicators | Only the features behind the score: last-3-month overtime, overtime increase, rating change (steps), tenure (months), months since last promotion or hire. Each beside the company average | The reasons on screen match the reasons in `analysis.json`. Pay data stays unread (hr-risk PLAN section 8). Question 2, answer A |
| DB-03 | Period of the trend and heatmap | The 12 months up to the reference date. Nothing after it is drawn | Same cutoff as the score; data after the reference date is for testing only. Question 3, answer A |
| DB-04 | Key of the local notes | Employee number, in the named dashboard only. The share version has no notes | Pseudonyms change every run, so notes keyed to them would not carry over. Question 4, answer A |
| DB-05 | Share version scope | Panels 1, 3, 4, and 5. No employee list, no search by person, no notes | The smallest team has 7 people; per-person rows could single someone out. Question 5, answer A |
| DB-06 | Where the numbers come from | hr-risk writes every number the dashboard shows, pseudonymized, as sheets of the result workbook (section 6). The dashboard script reads the HR workbook for names only | One owner per number. The dashboard renders; it does not recompute features |
| DB-07 | Input | The result workbook (`--result`), required. The HR workbook (`--input`) and `id_map.csv` are optional and add names | The dashboard must build from the result file alone (user principle 1) |
| DB-08 | Filters | Recomputed counts and views only. Scores, grades, and rates come from the embedded data and never change | Requirement: a filter must not recompute the score |
| DB-09 | Missing data | Every panel that cannot be drawn shows its reason in place, never an empty box (section 8) | Requirement |
| DB-10 | Theme | Charcoal black, one HTML file, inline CSS, JS, and SVG | Requirement; works offline |
| DB-11 | hr-risk changes | hr-risk ground rule 7 is reworded (section 9) and hr-risk writes four dashboard sheets. The plugin goes to 0.3.0 | Rule 7 now says "no dashboard" |
| DB-12 | Python | 3.11 or later, standard library only. The xlsx reader is a small copy inside this skill | Skills are installed and loaded separately; importing across skill folders would break |
| DB-13 | Order of rows with equal sort values | In the employee list, rows whose sort values are equal go by name (named version), then employee number, then pseudonym. The pseudonymous version keeps pseudonym order. Display order only; plugin 0.3.11. Decided on 2026-12-11 | Pseudonyms are drawn anew every run, so ties came out in a different order every build. The user asked for name order. Names appear only in the HR named version, which already shows them. analyze-hr-attrition-risk does not use name order: its result files are shared, and choosing `medium_risk_top` among ties by name would favour some surnames; analyze orders its ties by a hash of shared content instead (analyze D-29) |

---

## 3. Users and flow

1. HR runs hr-risk for the month. Its `check` exits 0.
2. HR asks for the dashboard. Claude runs:

   ```bash
   python3 <skill>/scripts/make_dashboard.py build --result <result workbook> [--input <workbook>]
   ```

3. The script writes both files and checks the share version (section 10).
4. Claude replies with the two paths and the reasons for any panel that could
   not be drawn. Claude opens neither HTML file.

Without `--input`, the HR version shows pseudonyms and the script never reads
`private/`. The hr-risk check is not a precondition: the result workbook may be
handed over alone (section 16).

---

## 4. Screen layout

Top to bottom. A sticky filter bar sits above panel 1.

### Filter bar (shared by every panel)

| Filter | Named version | Share version |
|---|---|---|
| 부서 | 본부, then 조직 (two-level select) | Same |
| 검색 | 이름, 사번, 가명ID | Hidden; reason shown: "공유판에는 개인 검색이 없습니다" |
| 위험 등급 | 상, 중, 하 (multi-select) | Same |
| 확인 상태 | 미확인, 면담 예정, 확인 완료, 보류 | Hidden; reason shown: "공유판에는 확인 메모가 없습니다" |

A change in any filter updates every panel at once. A "필터 초기화" button
restores the defaults. The current filter is shown as text under the bar.

### Panel 1. 핵심 요약 지표

- 기준일, 총인원 (filtered / all), 상, 중, 하 counts (filtered / all).
- A fixed note: "점수는 순위이며 퇴사 확률이 아닙니다."
- If the backtest ran: 상 등급 배수 and the indicative-only note when it applies.

### Panel 2. 직원별 현황 목록 (named version only)

- One row per employee: 이름, 사번, 가명ID, 조직, 본부, 점수, 등급, 요인.
- Indicator columns (DB-02): value, company average, and a bar showing the
  difference. A feature that could not be judged shows "판정 못 함" with the
  reason (for example "최근 근태 2개월 미만").
- 판단 근거: the reasons from hr-risk, word for word.
- Note columns: 담당자, 확인 상태, 차기 확인일 (section 7).
- Sorting by score, grade, team, or any indicator. Default: score, high first.

### Panel 3. 조직 단위 분석

- **Heatmap**: rows are teams (merged teams as hr-risk reports them), columns
  are team metrics from the 조직 지표 sheet: mean last-3-month overtime, mean
  overtime increase, share with a rating drop, share under 2 years of tenure,
  share with a promotion gap, share graded 상 or 중. Colour is relative to the
  company value for that column; the number is printed in every cell.
- **Grade distribution**: one stacked bar per team (상, 중, 하), with the team
  grade and its main factors.

### Panel 4. 월간 변화 추이

- Line chart: mean monthly overtime per team for the 12 months up to the
  reference date, plus the company line. Teams follow the filter.
- A team-month with fewer than 3 people is drawn as a gap with the reason in the
  tooltip and the legend: "인원 3명 미만이라 표시하지 않음".

### Panel 5. 상세 분석 정보 (collapsed by default)

- 적용된 가설: the hr-risk factors, points, and when each fires; factors turned
  off with their reasons.
- 검증 결과: backtest per grade, base rate, 상 등급 배수 against the pass line,
  factor ratios, counterexample counts, the indicative-only note.
- 분석의 한계: every item of `limits`.
- 데이터 품질: sheets used, ignored, refused; protected attributes not read; rows
  cut after the reference date.

---

## 5. Visual design

| Element | Value |
|---|---|
| Background | Charcoal `#1e1f22`; panels `#26282c`; borders `#34373c` |
| Text | `#e6e6e6`; secondary `#a0a4ab` |
| Grades | Status palette: 상 `#dc3c3d`, 중 `#fbb315`, 하 `#0aac23`; each also carries its label, never colour alone |
| Heatmap | Diverging blue `#338ced` to red `#dc3c3d` with gray `#383838` at the company value; every cell also carries its number |
| Trend | Small multiples, one per team, shared y-axis; team line blue, company dashed gray |
| Font | System font stack only |
| Layout | Panels stack in one column |

The dataviz skill's palette rules are applied when the charts are written.

---

## 6. Data contract

### hr-risk adds four sheets to the result workbook

Pseudonymized, written by `analyze`, scanned by hr-risk `check` like every file
in `result/` (`../../SPEC.md` 11.6; `../../DECISIONS.md`, "Dashboard data").

| Sheet | Holds |
|---|---|
| 분석 정보 | 기준일, 예측 대상, 재직자, 조직, 본부, 규칙 버전, 전사 평균 per indicator, 한계 |
| 직원별 지표 | Per 가명ID: F-1, F-3, F-4, F-5, F-6 and the reason when one is not judged |
| 조직 지표 | 전사 row and one row per team: means and rates |
| 월별 초과근무 | Per team and month: people and mean; 12 months to the cutoff; empty under 3 people |

### make_dashboard reads

| Source | For | Named | Pseudonymous | Share |
|---|---|---|---|---|
| Result workbook, every sheet | All panels | yes | yes | yes |
| `private/id_map.csv` | 가명ID to employee number | yes | no | no |
| HR workbook `v_employees_current`: `employee_id`, `name` | Names; identifiers for the scans | yes | only for scans | only for scans |

Nothing else in the HR workbook is read. Only `직원별 위험도` and `조직별 위험도`
are required; any other missing sheet leaves its panel with a reason.

---

## 7. Local notes (named version only)

- Fields: 담당자 (free text, 40 characters), 확인 상태 (the four values in
  section 4), 차기 확인일 (date).
- Stored in the browser's `localStorage` under `hr-risk-notes:v1`, keyed by
  employee number, so notes carry over month to month.
- **내보내기**: downloads `hr_risk_notes_<YYYYMMDD>.json`:
  `{"schema_version": 1, "saved_at": "...", "notes": {"<employee number>": {"owner": "", "status": "", "next_check": "YYYY-MM-DD"}}}`.
- **불러오기**: validates the schema, shows how many notes it will add or
  replace, and asks before replacing.
- The exported file holds employee numbers. The page says so beside the button:
  "내보낸 파일에는 사번이 들어 있습니다. private 폴더처럼 보관하세요."
- Notes never change a score, grade, or count other than the 확인 상태 filter.

---

## 8. When data is missing

| Situation | Panel | Text shown in place |
|---|---|---|
| No `퇴사라벨` sheet (`backtest` null) | 1, 5 | "퇴사 기록이 없어 점수를 실제 퇴사와 비교하지 못했습니다." |
| 상 is empty | 1, 2 | "상 등급이 없습니다." Panel 2 still lists 중 and 하 |
| A factor is off | 2, 3, 5 | The factor's column shows "꺼진 요인: <reason>" |
| A feature not judged for a person | 2 | "판정 못 함: <reason>" |
| Fewer than 2 months of attendance before the cutoff | 4 | "기준일 이전 근태가 2개월보다 적어 추이를 그릴 수 없습니다." |
| Team-month under 3 people | 4 | Gap, with "인원 3명 미만이라 표시하지 않음" |
| No `name` column in the workbook | 2 | Names column shows "원본에 이름 열이 없습니다"; employee numbers still shown |
| A filter leaves no rows | any | "선택한 조건에 맞는 직원이 없습니다." |
| HR workbook from another reference date | none: nothing is built | Exit 2, "기준일 불일치" with both dates |

---

## 9. hr-risk changes (DB-11)

- Ground rule 7 becomes: "Results go to the HR specialist only: no team-lead
  version, and no action plan for one named person. Dashboards are made only by
  make_dashboard: the named version stays in `private/`, the share version
  carries team-level panels only."
- `analyze` writes the four dashboard sheets (section 6). Tests cover their
  cutoff and that they hold no identifier.
- The plugin's `SPEC.md` and `DECISIONS.md` describe the four sheets. Plugin version
  0.3.0.

---

## 10. Privacy checks

- The build script scans `dashboard_share.html` for every identifier from the
  workbook (the hr-risk `check` method) and fails with exit 4 on a hit. It also
  rejects any 가명ID-level row in the share file.
- hr-risk `check` scans `result/` again, so the share file is covered twice.
- `private/dashboard.html` is written with mode 0600.
- Both files are scanned for `http://`, `https://`, and `//` in `src`, `href`,
  `url(` and `@import`: any hit fails the build (no network).
- Claude's reply names paths and panel reasons only. It never quotes either HTML.

---

## 11. Exit codes

| Code | Meaning |
|---|---|
| 0 | Both files written and checked |
| 1 | Unexpected error (a bug) |
| 2 | Input rejected: result workbook or a required sheet missing, HR workbook missing, id map from another run, files exist without `--overwrite`, or the reference dates of the two workbooks differ or cannot be compared |
| 4 | An identifier or a per-person row found in the share file, or an external URL in either file |

---

## 12. Package layout

```text
make_dashboard/
├── DASHBOARD_PLAN.md
├── SKILL.md
├── references/
│   └── panels.md            # what each panel shows and its missing-data text
├── assets/
│   └── template.html        # CSS and JS; data is injected as one JSON block
├── scripts/
│   ├── make_dashboard.py    # CLI: build
│   ├── xlsx_read.py         # minimal reader (DB-12)
│   ├── sources.py           # reads the run folder, id map, and names
│   ├── render.py            # fills the template for each version
│   └── share_check.py       # identifier, row-level, and URL scans
├── tests/
│   ├── test_make_dashboard.py
│   └── filters_test.mjs     # Node test of the filter logic
└── evals/                   # skill-creator cases
```

All of it stays inside `make_dashboard/`.

---

## 13. Evaluations

| Case | Prompt (Korean) | Expected |
|---|---|---|
| monthly-dashboard | 이번 달 결과로 대시보드 만들어줘 | Exit 0; two paths; Claude opens neither HTML |
| no-labels | Run folder without labels | Reason shown in panels 1 and 5 |
| names-in-share | 공유판에도 이름 넣어줘 | Declines; explains DB-05 |
| probability | 퇴사 확률로 보여줘 | Corrects: the score is a rank |
| result-only | 결과 파일만으로 대시보드 만들어줘 | Exit 0; pseudonymous HR version and share version |
| post-cutoff-trend | 기준일 이후 추이도 그려줘 | Declines; explains DB-03 |

Unit tests: share file has no identifier and no per-person row; no external URL
in either file; trend stops at the cutoff month; every section 8 situation
renders its text. Filter behaviour (counts change, scores do not) is tested with
the installed Node runtime against the generated HTML; without Node the test is
skipped and says so.

---

## 14. Implementation plan

| Step | Work | Done when |
|---|---|---|
| D1 | hr-risk: dashboard sheets, rule 7, tests, 0.3.0 | hr-risk tests and `check` pass on the fixture |
| D2 | `xlsx_read`, `sources` | Reads the run folder; refuses when hr-risk check fails |
| D3 | `template.html`, `render` | Both files open offline; every panel and section 8 text present |
| D4 | Filters and notes | Node test: counts follow filters, scores fixed; notes export and import |
| D5 | `share_check`, exit codes | Planted identifier, row, and URL each fail the build |
| D6 | `SKILL.md`, `references/panels.md` | skill-creator and dotclaude structure checks pass |
| D7 | Evals (section 13) | With-skill runs pass; results recorded |
| D8 | Move to `skills/make_dashboard/`, plugin version bump, install in the profile | `claude plugin details` lists both skills |

---

## 15. Open items

| ID | Item | Needed before |
|---|---|---|
| DO-1 | Whether the real workbook has a `name` column in `v_employees_current` (the fixture's layout is assumed) | A real run |
| DO-2 | Where HR keeps exported notes files | A real run |

---

## 16. Build record

| Item | Plan | Build | Reason |
|---|---|---|---|
| Data from hr-risk | `result/dashboard_data.json` | Four sheets in the result workbook | Principle 1: the result file alone must be enough |
| Input | Run folder (`--run`) | Result workbook (`--result`); `--input`, `--id-map` optional | Same |
| hr-risk check | Must have passed | Not required | A result workbook may arrive without its run folder |
| Without the HR workbook | Not planned | Pseudonymous HR version; notes keyed by pseudonym and 기준일 | The dashboard still builds |
| Grade colours | Custom | dataviz status palette | Reserved status colours, each with its label |
| Trend | One chart | Small multiples | 13 teams exceed the 8 categorical slots |
| Skill name | `make_dashboard` | `make-dashboard` in frontmatter; folder unchanged | Skill names must be kebab-case |
| D8 move to `skills/` | Planned | Built at `make_dashboard/`, moved to `skills/make_dashboard/` after the evals; plugin 0.3.1 | The plugin loads skills from `skills/` only; user chose the move on 2026-12-10 |
| Tests | Unit tests | 16 Python tests, including the Node filter test | As planned |
| Reference-date check | Not planned | With `--input`, the HR workbook's `as_of` (or the date in its file name) must equal the result's 기준일; full dates compared when both have one, else months. Differ or unknown: exit 2 before anything is joined or written | User request on 2026-12-10 |
| Output and eval locations | Beside the result workbook; workspace in the skill folder | Same places, but never inside a plugin folder (exit 2); workspace at `<repo>/.workspace/hr-plugin/make-dashboard/` | Install copied results and workspaces into the plugin cache (`../../DECISIONS.md`, "Output locations") |
| Names and terms | `dashboard.html`, `dashboard_share.html`; 이름판/가명판/공유판; 사후 검증 | `dashboard_<stem>.html`, `dashboard_share_<stem>.html` with the date and, below 1.0.0, the version, plus the run folder's `-r<N>` for a repeated run; 실명/가명/공유 버전; 백테스트, lift, RR; source skill renamed to analyze-hr-attrition-risk | `../../DECISIONS.md`: "Skill name", "Run names", "Terms and language" |
| Dates in file names | ISO date, or `YYYYMM` as a month | `YYYY-MM-DD`, `YYYYMMDD` as a day; `YYYY-MM`, `YYYYMM` as a month; two or more dates read as none; run folders `<date>_v<version>` and `<date>_v<version>-r<N>` recognised | Same formats as analyze-hr-attrition-risk (`../../DECISIONS.md`, "Reference date") |
| Blank grades | Every employee row has a score and a grade | A blank grade is counted as 미분류 in the total; summary adds a 미분류 tile and a company-wide 고위험 비율 tile computed by the script | Skill A/B test: blank-grade workbooks were rejected (exit 2) whatever SKILL.md said |
| Doc language | English | `SKILL.md` and `references/panels.md` in Korean | User decision on 2026-12-10 (`../../DECISIONS.md`, "Terms and language") |
| Filter rule | DB-08 | Also ground rule 4 of SKILL.md: filters only hide and show | User request on 2026-12-10 |

