// Open one dashboard in headless Chrome and check that the filters behave as the plan says:
// every panel follows the department filter, the grade filter changes counts and rows but
// never a score or the totals, and the reset restores the first view.
//
// Usage: node browser_check.mjs <dashboard.html>
// Prints one JSON object of counts and booleans (never a name or an employee number) and
// exits 0 when every check passes, 1 when one fails, 77 when Chrome is not found.
// Chrome talks to this script over a local DevTools socket on 127.0.0.1 only.

import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const CHROME = process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const page = process.argv[2];
if (!existsSync(CHROME)) { console.log(JSON.stringify({ skipped: "Chrome not found" })); process.exit(77); }

const profile = mkdtempSync(join(tmpdir(), "dash-chrome-"));
const chrome = spawn(CHROME, ["--headless=new", "--disable-gpu", "--no-first-run", "--remote-debugging-port=0",
  `--user-data-dir=${profile}`, pathToFileURL(page).href], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The checks run inside the page; they return counts and booleans only.
const CHECKS = String.raw`(() => {
  const D = JSON.parse(document.getElementById("dashboard-data").textContent);
  const $ = (s) => document.querySelector(s), $$ = (s) => [...document.querySelectorAll(s)];
  const fire = (el, type = "change") => el.dispatchEvent(new Event(type));
  const tiles = () => $$("#tiles .v").map((e) => e.textContent).join("|");
  const peopleRows = () => $$("#p2-body tbody tr");
  const scoreCol = D.version === "named" ? 5 : 3, pidCol = D.version === "named" ? 2 : 0;
  const scoresKept = () => peopleRows().every((tr) => {
    const p = D.people.find((x) => x.pid === tr.children[pidCol].textContent);
    return p && String(p.score === null ? "-" : p.score) === tr.children[scoreCol].textContent;
  });
  const out = { version: D.version, scriptRan: $$("#tiles .tile").length === 6 };
  const tiles0 = tiles(), rows0 = peopleRows().length;
  out.rowsAtStart = rows0;
  out.rowsMatchData = D.people ? rows0 === D.people.length : rows0 === 0;

  const division = D.teams[0].division, inDiv = D.teams.filter((t) => t.division === division);
  $("#f-division").value = division; fire($("#f-division"));
  out.divisionBars = $$("#bars-body .bars > div").length / 2 === inDiv.length;
  out.divisionHeat = D.company ? $$("#heat-body tbody tr").length - 1 === inDiv.length : true;
  out.divisionCharts = D.company ? $$("#trend-body .chart").length === inDiv.length : true;
  const n = Number(($("#filtered-line").textContent.match(/필터 결과: (\d+)명/) || [])[1]);
  out.divisionCount = n === inDiv.reduce((a, t) => a + t.n, 0);
  out.divisionRows = D.people ? peopleRows().length === D.people.filter((p) => p.division === division).length : true;

  const high = $('.f-grade[value="상"]'); high.checked = false; fire(high);
  const m = Number(($("#filtered-line").textContent.match(/필터 결과: (\d+)명/) || [])[1]);
  const expected = inDiv.reduce((a, t) => a + (t.hidden ? 0 : t.n - t.grades["상"]), 0);
  out.gradeCount = m === expected;
  out.gradeRows = D.people ? peopleRows().length === D.people.filter((p) => p.division === division && p.grade !== "상").length
    && peopleRows().every((tr) => { const p = D.people.find((x) => x.pid === tr.children[pidCol].textContent); return p && p.grade !== "상"; }) : true;
  out.scoresUnchanged = D.people ? scoresKept() : true;
  out.totalsUnchanged = tiles() === tiles0;
  out.heatIgnoresGrade = D.company ? $$("#heat-body tbody tr").length - 1 === inDiv.length : true;

  $("#f-reset").click();
  out.resetRows = peopleRows().length === rows0;
  out.resetLine = $("#filtered-line").textContent === "";
  out.resetTotals = tiles() === tiles0;
  return out;
})()`;

let exitCode = 1;
try {
  let port = null;
  for (let i = 0; i < 100 && !port; i++) {
    await sleep(100);
    const file = join(profile, "DevToolsActivePort");
    if (existsSync(file)) port = readFileSync(file, "utf8").split("\n")[0].trim() || null;
  }
  if (!port) throw new Error("Chrome did not open a DevTools port");
  let target = null;
  for (let i = 0; i < 50 && !target; i++) {
    await sleep(100);
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    target = list.find((t) => t.type === "page" && t.url.startsWith("file:"));
  }
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (e) => { const msg = JSON.parse(e.data); if (pending.has(msg.id)) { pending.get(msg.id)(msg); pending.delete(msg.id); } };
  const send = (method, params = {}) => new Promise((resolve) => { const i = ++id; pending.set(i, resolve); ws.send(JSON.stringify({ id: i, method, params })); });
  const evaluate = async (expression) => {
    const msg = await send("Runtime.evaluate", { expression, returnByValue: true });
    if (msg.result.exceptionDetails) throw new Error("the page threw an exception");
    return msg.result.result.value;
  };
  for (let i = 0; i < 50 && (await evaluate("document.readyState")) !== "complete"; i++) await sleep(100);
  const out = await evaluate(CHECKS);
  const failed = Object.entries(out).filter(([, v]) => v === false).map(([k]) => k);
  console.log(JSON.stringify({ ...out, failed }));
  exitCode = failed.length ? 1 : 0;
  ws.close();
} catch (err) {
  console.log(JSON.stringify({ error: err.message }));
} finally {
  chrome.kill();
  await sleep(200);
  rmSync(profile, { recursive: true, force: true });
}
process.exit(exitCode);
