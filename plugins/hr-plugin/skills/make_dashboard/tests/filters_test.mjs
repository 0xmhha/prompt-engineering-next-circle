// Filter behaviour of a generated dashboard, run by test_make_dashboard.py.
// HRD_LOGIC holds the page's logic script and HRD_DATA its embedded JSON.
// Checks: filters change what is counted, never a score or a grade.
import assert from "node:assert/strict";
import vm from "node:vm";

const context = { module: { exports: {} } };
vm.runInNewContext(process.env.HRD_LOGIC, context);
const HRD = context.module.exports;
const data = JSON.parse(process.env.HRD_DATA);
const before = JSON.stringify(data.employees.map((e) => [e.pid, e.score, e.grade]));
const teamsBefore = JSON.stringify(data.teams.map((t) => [t.name, t.grade, t.counts]));
const notes = {};

const all = HRD.defaultFilter();
const filters = [
  all,
  { ...all, grades: ["상"] },
  { ...all, grades: ["중", "하"] },
  { ...all, grades: [] },
  { ...all, dept: "div:" + data.teams[0].division },
  { ...all, dept: "team:" + HRD.teamKey(data.teams[0]) },
  { ...all, query: data.employees.length ? data.employees[0].pid : "x" },
  { ...all, status: "확인 완료" },
];

for (const f of filters) {
  const filtered = data.variant === "share" ? [] : HRD.filterEmployees(data, f, notes);
  const s = HRD.summary(data, f, filtered);
  const teams = HRD.visibleTeams(data, f, filtered);
  // Summary counts agree with the per-team counts shown in panel 3.
  const perTeam = teams.reduce((n, t) => n + HRD.total(HRD.teamCounts(data, t, f, filtered)), 0);
  assert.equal(s.people, perTeam, "summary and team counts disagree");
  for (const g of HRD.GRADES) if (!f.grades.includes(g)) assert.equal(s.counts[g], 0);
  if (data.variant !== "share") {
    for (const e of filtered) assert.ok(HRD.matchGrade(e.grade, f));
    // Unclassified people never hide behind a grade filter that was narrowed.
    if (f.grades.length !== HRD.GRADES.length) assert.ok(filtered.every((e) => e.grade !== HRD.UNCLASSIFIED));
  }
}

// The unfiltered view counts everyone.
const everyone = HRD.summary(data, all, data.variant === "share" ? [] : HRD.filterEmployees(data, all, notes));
const total = data.teams.reduce((n, t) => n + t.counts["상"] + t.counts["중"] + t.counts["하"] + t.unclassified, 0);
assert.equal(everyone.people, total);
assert.equal(everyone.people, data.totals.people, "the unfiltered view and the company total disagree");

// A status filter uses notes; with no notes everyone is 미확인.
if (data.variant !== "share") {
  assert.equal(HRD.filterEmployees(data, { ...all, status: "미확인" }, notes).length, data.employees.length);
  const key = HRD.noteKey(data, data.employees[0]);
  const marked = HRD.filterEmployees(data, { ...all, status: "보류" }, { [key]: { status: "보류" } });
  assert.equal(marked.length, 1);
}

// Rows with equal sort values: name, then employee number, then pseudonym (DB-13).
const tied = [
  { pid: "P-001", name: "하윤", emp: "9300003" },
  { pid: "P-002", name: "가온", emp: "9300002" },
  { pid: "P-003", name: "가온", emp: "9300001" },
];
assert.deepEqual(tied.slice().sort(HRD.compareTies).map((e) => e.pid), ["P-003", "P-002", "P-001"]);
const unnamed = [{ pid: "P-010" }, { pid: "P-002" }];
assert.deepEqual(unnamed.slice().sort(HRD.compareTies).map((e) => e.pid), ["P-002", "P-010"]);

assert.equal(JSON.stringify(data.employees.map((e) => [e.pid, e.score, e.grade])), before, "a score or grade changed");
assert.equal(JSON.stringify(data.teams.map((t) => [t.name, t.grade, t.counts])), teamsBefore, "a team changed");
console.log(`ok: ${data.variant}, ${filters.length} filters`);
