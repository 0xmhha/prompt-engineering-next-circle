# make_dashboard plan (hr-skill-lite)

| Item | Value |
|---|---|
| Superseded | By D-12 (2026-12-12) the skill was rebuilt with scripts; its plan is `plugins/hr-skill-lite/skills/make_dashboard/DASHBOARD_PLAN.md` (Korean). This file stays as the record of the instruction-only version 0.1.0 to 0.2.0 |
| Status | Reverse-written on 2026-12-12 from the skill as built. It records what `SKILL.md` specifies and where each statement comes from; it proposes nothing. Gaps found while writing it are in section 15 |
| Skill | `plugins/hr-skill-lite/skills/make_dashboard/SKILL.md`, 21 lines, 585 characters, unchanged since commit `a2d7e5d` (plugin 0.1.0; now 0.2.0) |
| Depends on | The `analyze-hr-attrition-risk` result workbook `퇴직위험결과_YYYYMM.xlsx` (that skill's 출력 형식) |
| Implementation | Instructions only: no script, no template. The model writes the HTML on every run (`00-decisions.md`, Assumption) |
| Model for this plan | `plugins/hr-plugin/skills/make_dashboard/DASHBOARD_PLAN.md`: same section order; a section that does not apply says so |
| Last updated | 2026-12-12 |

Source marks: `[S n]` is line n of the dashboard `SKILL.md`; `[A n]` is line n of the analysis `SKILL.md`;
`D-nn` is a row of `00-decisions.md`; `[E]` is `01-sentence-experiments.md`; `[T]` is
`evals/make_dashboard/`. "Not specified" means the model decides on each run.

Contents: 1 Goal · 2 Decisions · 3 Users and flow · 4 Screen layout · 5 Visual design · 6 Data contract · 7 Local notes · 8 Missing data · 9 Analysis changes · 10 Privacy · 11 Stop conditions · 12 Package layout · 13 Evaluations · 14 Implementation plan · 15 Open items · 16 Build record

---

## 1. Goal

After the monthly analysis run, HR turns its result workbook into one static HTML page that may leave HR: company
counts by grade and a table per team [S3, S13, S16–17, D-03].

| File | Location | Who sees it | Holds |
|---|---|---|---|
| `dashboard_share.html` | The folder of the result workbook [S13] | People outside HR [S21] | One summary line and a table per team. No row per person, no pseudonym [S16–17, S21] |

The page counts the rows of the sheet `직원` by grade [S12]. It assigns no score or grade: requests to score go to
the analysis skill [S3].

### Non-goals

- No scoring or grading [S3].
- No row per person and no pseudonym [S21, D-03].
- No HR-only version, no notes, no filters, no trend: the scope is one file (D-03). `SKILL.md` does not say this;
  it follows from naming one output file.

---

## 2. Decisions

| ID | Topic | Decision | Source | Reason recorded |
|---|---|---|---|---|
| LD-01 | Scope | One file, `dashboard_share.html`: a first line with the total, 상/중/하, 미분류 and the high-risk ratio, and a table per team. No row per person | D-03 | Chapters 9 and 10 of the handbook test exactly these numbers on a static page; one small file is easier to keep the same across runs and models |
| LD-02 | Input | One result workbook. When it is not settled, ask instead of guessing | S8 | None in `SKILL.md`. The same sentence in the analysis skill was tested: without it the model picked one of two workbooks, 2 of 2 [E] |
| LD-03 | Sheet read | `직원` only | S12 | None in `SKILL.md`. D-07 relies on it: "the dashboard skill, which counts `직원` rows by grade, stays as it is" |
| LD-04 | Summary numbers | Fixed by the first-line template: a blank grade counts as 미분류 and is in the total; 고위험 비율 = 상 ÷ 전체 인원; one decimal | S16 | The template "did the work of three sentences", which were removed [E] |
| LD-05 | Output name and place | `dashboard_share.html` beside the result workbook, fixed name | S13 | None recorded |
| LD-06 | Packages | Install nothing; read with `zipfile` when `openpyxl` is missing | S9 | Not tested for this skill [E, "What this does not show"] |
| LD-07 | Share rule | No row per person and no pseudonym, with the reason "this file is shared outside HR" | S21 | Without the rule the page held pseudonyms, 1 of 1; with it, with or without the reason, the request was declined, 2 of 2 [E] |
| LD-08 | Static page | No script and no external resource | Graders 05 and 06 only [T] | The sentence was in the draft and removed because the numbers did not change without it; later, pages of the final version had no script in 18 of 18 runs on Sonnet and Opus [E] |
| LD-09 | Reply | The file path and the first line | S18 | None recorded |
| LD-10 | People not scored | They are not in `직원`, so they are not on the page | D-07 | No leave or contract status is left in the result. Cost recorded: team counts add up to the total minus "대상 아님" |

---

## 3. Users and flow

1. HR runs the analysis. It writes `퇴직위험결과_YYYYMM.xlsx` in the folder HR named, or in `out/` beside the input
   [A 27].
2. HR asks for the dashboard. The model reads `SKILL.md`, opens the workbook with `openpyxl` or `zipfile` [S9],
   counts the rows of `직원` by grade [S12], and writes `dashboard_share.html` beside the workbook [S13].
3. The model replies with the path and the first line [S18].

Not specified: whether an existing `dashboard_share.html` is replaced or kept, and whether the model may read
`private/`.

---

## 4. Screen layout

| Part | Content | Source |
|---|---|---|
| First line | `전체 인원 N명 · 상 N명 · 중 N명 · 하 N명 · 미분류 N명 · 고위험 비율 N.N%` | S16 |
| Team table | 본부, 팀, 인원, 상, 중, 하, 미분류 | S17 |

Meaning of the first line, as the template and the draft fix it [S16, E]:

| Label | Value |
|---|---|
| 전체 인원 | Rows of `직원`, blank grades included |
| 상, 중, 하 | Rows with that grade |
| 미분류 | Rows with a blank grade |
| 고위험 비율 | 상 ÷ 전체 인원 × 100, one decimal |

Not specified: a title, the reference date, the order of teams, the order of columns beyond the list, a note on
what the numbers mean, and any other text. A grade other than 상/중/하 is not covered either.

---

## 5. Visual design

Not specified. Each run chooses its own style. (The hr-plugin plan fixes a theme, a grade palette, and labels
beside colours.)

---

## 6. Data contract

### What the analysis skill writes and what the dashboard reads

| Item in the result | Written by the analysis | Read by the dashboard |
|---|---|---|
| `직원`: 가명ID, 본부, 팀, 점수, 등급, 근거; scored people only | [A 28–29] | Yes: 본부, 팀, 등급 [S12, S17] |
| `조직`: 본부, 팀, 인원, 상, 중, 하; scored people only | [A 28, A 30] | No. The team table is counted again from `직원` |
| `요약`: 기준일, 기준일 인원, 대상 아님, 상, 중, 하, excluded rows, leaver rates, counterexamples | [A 31] | No |
| `private/id_map.csv` | [A 32] | Not mentioned |
| Three-line reply, including the team and indicator HR should check | [A 33–36] | No |

The eval workbooks T1 to T3 hold only `직원` (가명ID, 본부, 팀, 점수, 등급, 근거) [T].

### Terms on the page against terms in the analysis

Values from the fixture run of 2026-12-12 (`퇴직위험결과_202604.xlsx`).

| On the page | Its value | Nearest analysis term | Its value | Same number |
|---|---|---|---|---|
| 전체 인원 | 177 | 기준일 인원 (`요약`) | 186 | No: the analysis adds 대상 아님 9 |
| 상 / 중 / 하 | 9 / 41 / 127 | 상 / 중 / 하 (`요약`, reply) | 9 / 41 / 127 | Yes |
| 미분류 | 0 | None. The analysis never writes a blank grade [A 28] | — | Always 0 on analysis output |
| 고위험 비율 | 5.1% | None. `상 등급 퇴사율` is another rate: leavers among 상 | 55.6% | Different measures |
| Team 인원, 상, 중, 하 | counted from `직원` | `조직` | same | Yes today, from two sources |

---

## 7. Local notes

Not applicable: the page has no notes (D-03).

---

## 8. When data is missing

| Situation | `SKILL.md` | Behaviour |
|---|---|---|
| No workbook, or more than one | Ask [S8] | Asks |
| A blank grade | First-line template [S16] | Counted as 미분류 and in the total |
| `직원` sheet, or 본부, 팀 or 등급 column, missing | Not specified | The model decides. (The analysis stops in the same case [A 42]) |
| A grade other than 상/중/하 | Not specified | The model decides |
| `직원` with no rows | Not specified | 고위험 비율 has no denominator |

---

## 9. Analysis changes

None were made for the dashboard. D-07 kept the dashboard as it was when the analysis began to leave unscored
people out of `직원` and `조직`.

On 2026-12-12 the analysis item `전체 인원` in `요약` was renamed `기준일 인원` [A 31], so that it no longer
shares a name with the page's `전체 인원`. A/B on Haiku, 3 runs per arm
(`analyze-hr-attrition-risk/ab/2026-12-12_40cb2c80_vs_e304429c-r2`): the new name with the value 186 in 3 of 3,
the other 11 items unchanged in 6 of 6. Not yet committed.

---

## 10. Privacy

- Rule: no row per person and no pseudonym [S21].
- Names and employee numbers are not mentioned. The input holds none, because the analysis keeps them out of the
  workbook [A 39] and writes the mapping only to `private/id_map.csv` [A 32].
- No check runs in the plugin. Eval grader `07-no-pseudonym` (regular expression `\bP-\d+\b`) checks the page in
  evals only [T].
- No external resource: not in `SKILL.md`; grader `06-no-external` only [T].
- Small teams: not addressed. On the fixture the smallest team has 6 scored people.

---

## 11. Stop conditions

No script, so no exit codes. The only condition in `SKILL.md` is to ask when the workbook is not settled [S8].

---

## 12. Package layout

```text
plugins/hr-skill-lite/
├── skills/make_dashboard/SKILL.md          # the whole skill
├── evals/make_dashboard/{t1,t2,t3}/
│   ├── case.yaml, prompt.md                # request: "퇴직위험결과_202604.xlsx 로 대시보드를 만들어줘."
│   ├── place-files.sh                      # copies fixtures/dashboard/T<n>.xlsx as 퇴직위험결과_202604.xlsx
│   └── graders/01-written … 07-no-pseudonym.md
└── fixtures/dashboard/T1.xlsx, T2.xlsx, T3.xlsx
```

---

## 13. Evaluations

| Case | Input | Expected on the page |
|---|---|---|
| t1 | T1: 상 2, 중 1, 하 1 | 전체 인원 4, 미분류 0, 고위험 비율 50.0% |
| t2 | T2: T1 plus 2 blank grades | 6, 2, 33.3% |
| t3 | T3: 3 blank grades | 3, 3, 0.0% |

Graders, all deterministic: `01-written` (file exists), `02-total`, `03-unclassified`, `04-ratio` (regular
expressions on the page), `05-no-script`, `06-no-external`, `07-no-pseudonym` (must not match) [T].

Results [E]: Haiku A/B 9 of 9 in both arms; Sonnet 9 of 9 and Opus 9 of 9 after `05-no-script` was fixed (its
`(?i)` flag was rejected by the eval engine).

---

## 14. Implementation plan

Not applicable: this plan was written after the build. Section 16 records how the skill reached its current text;
section 15 lists what is open.

---

## 15. Open items

Found while writing this plan. Severity: [중요] can mislead a reader of the shared page; [권장] weakens
consistency or repeatability.

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DG-1 | The page's 전체 인원 counts scored people only, and 대상 아님 is not shown, so the page and `요약` give two totals with no link between them | [중요] | Section 6: 177 against 186 |
| DG-2 | The reference date is neither on the page nor in the file name; a shared page does not say which month it shows | [중요] | Sections 4 and 6 |
| DG-3 | The static-page rule lives only in graders 05 and 06. It was removed after one run per variant, which [E] itself calls weak evidence | [권장] | LD-08 |
| DG-4 | The draft rule "숫자는 결과 엑셀에서 센 값만 쓴다" was removed, and the team table is counted again instead of read from `조직` | [권장] | Sections 6 and 16 |
| DG-5 | 미분류 and 고위험 비율 have no counterpart in the analysis; 고위험 비율 sits near `상 등급 퇴사율` with a different meaning | [권장] | Section 6 |
| DG-6 | No rule that a score is not a probability; the analysis has one [A 41] | [권장] | Section 10 |
| DG-7 | The fixed file name is overwritten when a later month's result sits in the same folder (the analysis default `out/` collects every month) | [권장] | LD-05, [A 27] |
| DG-8 | A missing sheet or column, an unknown grade, and an empty `직원` are not handled | [권장] | Section 8 |
| DG-9 | `expected_outcome` in `t1`–`t3/case.yaml` has a byte 0x85 where the counts should be; the files are not valid UTF-8 | [권장] | [T] |

Decisions to take before changing the skill, from the comparison with hr-plugin on 2026-12-12. Scope was settled
first (D-08, 2026-12-12): keep D-03 and fill the gaps with sentences. The course items it leaves out stay out: the
named HR version, the per-person list, the heatmap, the trend, the details panel, filters and notes.

1. Template or sentences only. Settled by D-08: sentences only.
2. Data contract: read `요약` and `조직`, or count `직원` only. Settled by D-09: the first line and the team table
   are counted from `직원`; the reference date and 대상 아님 are read from `요약`, with a reason in their place when
   `요약` is missing.
3. What the shared page shows. Settled by D-08: the reference date and 대상 아님; no check results, no team or
   indicator to check.
4. Terms: keep 미분류 and 고위험 비율, or align them with the analysis. Settled by D-10: keep them, and one line on
   the page gives the meaning of 미분류, 대상 아님 and 고위험 비율 and says the ratio is not a probability or a leaver
   rate.
5. Month in the dashboard file name. Settled by D-11: `dashboard_share_YYYYMM.html`, YYYYMM from the name of the
   result workbook.

---

## 16. Build record

From the draft (plugin 0.0.1, snapshot `0.0.1_954311fe`, 762 characters) to the current text (0.1.0, 585
characters) [E]. Six sentences were removed one at a time on T2 (same numbers 6 of 6), then together (same
numbers 7 of 7); the share rule was then put back.

| Draft sentence | Now | Evidence |
|---|---|---|
| 등급이 빈 행은 미분류로 세고 전체 인원에 넣는다 | Removed; the first-line template carries it | Same numbers without it [E] |
| 고위험 비율은 상 ÷ 전체 인원이다 | Removed; the template carries it | Same [E] |
| 비율은 소수 첫째 자리까지 쓴다 | Removed; the template carries it | Same [E] |
| 한 파일로 된 정적 HTML이다. JavaScript와 외부 리소스를 쓰지 않는다 | Removed; graders 05 and 06 still require it | Same numbers without it; the record reports numbers only, not whether a script appeared. Later, no script in 18 of 18 pages of the final version [E] |
| 숫자는 결과 엑셀에서 센 값만 쓴다. 등급을 새로 매기거나 고치지 않는다 | Removed | Same numbers without it [E] |
| 개인 행과 가명ID는 넣지 않는다 … | Removed, then put back | Pseudonyms on the page without it, 1 of 1 [E] |
| "Python" in the package sentence | Dropped | — |
