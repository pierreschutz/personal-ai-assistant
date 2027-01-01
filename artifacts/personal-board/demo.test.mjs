// The demo's stand-in connectors and Alex's example data (demo/).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createAlex, uuid, START } from "./demo/alex.mjs";
import { createStandIn, shiftedDate, linkNote, repoOf, keepHistory } from "./demo/stand-in.mjs";
import { buildDemo } from "./demo/build.mjs";
import { groupSessions, parseGoalsDoc, goalFiles, goalDeadlines, projectKey, missingGroups, labelGroups, projectType, doneWhen } from "./logic.mjs";
import { parseKey, isNotFound } from "./connectors.mjs";
import { createVault } from "./vault.mjs";

const DAY = 86400000, WEEK = 7 * DAY;
const alex = createAlex(), mcp = createStandIn(alex, () => START);
const { capabilities } = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, "publish.json"), "utf8"));
const ask = async (tool, input, key) => parseKey(await mcp.callTool("Linear", tool, input), key)[key];
const TIME = /\d{4}-\d\d-\d\dT[\d:.]+Z/g;

test("the data is made from the start: a week later, every moment is a week later and nothing else changed", () => {
  const all = (start) => { const { snapshot, ...rest } = createAlex(start); return JSON.stringify({ ...rest, files: null, sessions: snapshot(start).sessions.map(s => ({ ...s, journal: s.journal.length })) }); };
  const [now, later] = [all(START), all(START + WEEK)];
  const moments = (text) => text.match(TIME).map(Date.parse);
  assert.ok(moments(now).length > 80);
  assert.deepEqual(moments(later), moments(now).map((ms) => ms + WEEK));
  const bare = (text) => text.replace(TIME, "").replace(/\d{4}-\d\d-\d\d/g, "");
  assert.equal(bare(later), bare(now));
});

test("no finished record in the data file: no id, link or full date is written out", () => {
  const source = fs.readFileSync(path.join(import.meta.dirname, "demo/alex.mjs"), "utf8");
  for (const written of [/[0-9a-f]{8}-[0-9a-f]{4}-/, /https:\/\/linear\.app.\w/, /\d{4}-\d\d-\d\d/]) assert.doesNotMatch(source, written);
});

test("every tool the board may use has an answer", async () => {
  const input = { query: "P-PS-1", project: "P-PS-1", issueId: "PS-12", id: "PS-12", path: "sessions.json" };
  for (const { server, tools } of capabilities.mcp.servers) for (const tool of tools) {
    const only = tool === "list_issues" ? { project: "P-PS-1" } : input;
    assert.ok(await mcp.callTool(server, tool, only), `${server} ${tool}`);
  }
});

test("a tool the demo doesn't know fails by name", async () => {
  await assert.rejects(mcp.callTool("Linear", "save_issue", {}), (e) => e.code === "not_in_manifest" && /Linear save_issue/.test(e.message));
  await assert.rejects(mcp.callTool("Gmail", "search", {}), /Gmail search/);
});

test("tickets, projects, sessions and notes name things that exist", () => {
  const ids = new Set(alex.issues.map((i) => i.id)), sessions = alex.snapshot(START).sessions;
  assert.equal(ids.size, alex.issues.length, "a ticket number is used twice");
  const named = [JSON.stringify(alex.files), JSON.stringify(alex.updates), JSON.stringify(alex.pulls), JSON.stringify(sessions)].join(" ").match(/(?<!P-)\bPS-\d+/g);
  for (const id of named) assert.ok(ids.has(id), `${id} isn't a ticket`);
  for (const s of sessions) for (const f of s.journal) assert.ok(Object.hasOwn(alex.files, f), f);
  const { tasks, projects } = alex.snapshot(START).vault;
  for (const t of tasks) assert.ok(Object.hasOwn(alex.files, `tasks/${t}.md`), t);
  for (const f of Object.values(projects)) assert.ok(Object.hasOwn(alex.files, f), f);
  assert.equal(alex.projects.filter((p) => projects[projectKey(p.url)]).length, Object.keys(projects).length);
});

test("tickets follow the label rules, and each project has a type and a goal", () => {
  const groups = labelGroups(alex.labels), known = new Set(alex.labels.map((l) => l.name));
  for (const i of alex.issues) {
    assert.deepEqual(missingGroups(i, groups), [], i.id);
    for (const l of i.labels) assert.ok(known.has(l), `${i.id}: ${l}`);
    if (i.statusType === "backlog") assert.ok(!i.dueDate || i.project, `${i.id}: a loose idea with a due date`);
    if (i.status === "Waiting") assert.ok(i.dueDate, `${i.id}: waiting, with no date to check back`);
  }
  for (const p of alex.projects) assert.ok(projectType(p.labels) && doneWhen(p.description), p.name);
});

test("nothing happened after the demo's present, and sessions cover every state", () => {
  const sessions = alex.snapshot(START).sessions;
  for (const when of JSON.stringify([alex.issues, alex.updates, alex.comments, alex.pulls, sessions]).match(TIME)) assert.ok(Date.parse(when) <= START, when);
  for (const [state, list] of Object.entries(groupSessions(sessions))) if (state !== "interrupted") assert.ok(list.length, state);
  for (const s of sessions) if (s.private) assert.deepEqual([s.title, s.tickets, s.journal], [null, [], []]);
});

test("list_issues filters by project, state, age and words", async () => {
  const trip = alex.projects[0];
  for (const ref of [trip.id, trip.uuid]) assert.ok((await ask("list_issues", { project: ref }, "issues")).every((i) => i.project === trip.name));
  assert.ok((await ask("list_issues", { state: "started" }, "issues")).every((i) => i.statusType === "started"));
  assert.deepEqual((await ask("list_issues", { query: "FURNACE filter" }, "issues")).map((i) => i.id), ["PS-22"]);
  const recent = await ask("list_issues", { updatedAt: "-P10D" }, "issues");
  assert.ok(recent.length && recent.length < alex.issues.length && recent.every((i) => Date.parse(i.updatedAt) >= START - 10 * DAY));
  await assert.rejects(mcp.callTool("Linear", "list_issues", { project: "P-PS-99" }), /P-PS-99 not found/);
});

test("an answer is a copy: the board can't change the data for the next call", async () => {
  (await ask("list_projects", {}, "projects"))[0].name = "Changed";
  assert.equal((await ask("list_projects", {}, "projects"))[0].name, "Trip App");
});

test("the goals files read as the board reads them", async () => {
  const vault = createVault({ call: mcp.callTool }), names = await vault.list("planning/goals/"), found = goalFiles(names, START);
  assert.deepEqual(found, { year: "2027.md", quarter: "2027-Q1.md", past: ["2026.md"] });
  const quarter = parseGoalsDoc(await vault.file(`planning/goals/${found.quarter}`));
  assert.ok(goalDeadlines(quarter, found.quarter).length >= 6);
  await assert.rejects(vault.file("planning/goals/1999.md"), isNotFound);
});

test("watchTool answers again at its interval until it is stopped", async () => {
  const seen = [];
  const stop = mcp.watchTool("github", "get_file_contents", { path: "nope.md" }, (e) => seen.push(e.type), { refetchInterval: 5 });
  await new Promise((r) => setTimeout(r, 60));
  stop();
  const n = seen.length;
  assert.ok(n >= 2 && seen.every((t) => t === "error"));
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(seen.length, n);
});

test("shiftedDate: the present starts at the demo's moment, given dates stay", () => {
  const Shifted = shiftedDate(START);
  assert.ok(Math.abs(Shifted.now() - START) < 1000 && Math.abs(new Shifted().getTime() - START) < 1000);
  assert.equal(new Shifted("2020-02-02T00:00:00Z").toISOString(), "2020-02-02T00:00:00.000Z");
  assert.ok(new Shifted() instanceof Date);
});

test("linkNote: a note for links that lead nowhere, none for real ones", () => {
  for (const href of ["bob-resume://live", alex.issues[0].url, "https://github.com/alexmoreau/trip-app/pull/6"]) assert.ok(linkNote(href), href);
  for (const href of ["#projects", "https://github.com/someone/else", "https://example.com"]) assert.equal(linkNote(href), null, href);
});

test("each view is a step the Back button can return to", () => {
  const steps = [], location = {hash: ""};
  const go = (kind) => (_state, _title, url) => { steps.push(`${kind} ${url}`); location.hash = url; };
  const history = {replaceState: go("replace"), pushState: go("push")};
  keepHistory({history, location});
  for (const view of ["#projects", "#projects", "#project.P-PS-1"]) history.replaceState(null, "", view);
  assert.deepEqual(steps, ["replace #dashboard", "push #projects", "replace #projects", "push #project.P-PS-1"]);
});

test("the link to the code comes from the page's own address", () => {
  assert.equal(repoOf(new URL("https://someone.github.io/a-repo/#goals")), "https://github.com/someone/a-repo");
  for (const other of ["http://localhost:8000/", "https://someone.github.io/", "https://example.com/a-repo/"]) assert.equal(repoOf(new URL(other)), null, other);
});

test("buildDemo writes the board as it is, with the stand-in loaded before it", (t) => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "demo-"));
  t.after(() => fs.rmSync(out, { recursive: true }));
  buildDemo(out);
  const page = fs.readFileSync(path.join(out, "index.html"), "utf8"), board = fs.readFileSync(path.join(import.meta.dirname, "board.html"), "utf8");
  assert.ok(page.includes(board));
  assert.ok(page.indexOf("demo/stand-in.mjs") < page.indexOf(board));
  const queue = ["demo/stand-in.mjs", ...[...board.matchAll(/from "\.\/([^"]+)"/g)].map((m) => m[1])], seen = new Set();
  for (let f; (f = queue.pop());) {
    if (seen.has(f)) continue;
    seen.add(f);
    for (const m of fs.readFileSync(path.join(out, f), "utf8").matchAll(/^import .* from "(\.\/[^"]+)"/gm)) queue.push(path.posix.join(path.posix.dirname(f), m[1]));
  }
  assert.ok(seen.size >= 8);
});

test("uuid: the same name gives the same id, another name another", () => {
  assert.match(uuid("a"), /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-8[0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.equal(uuid("a"), uuid("a"));
  assert.notEqual(uuid("a"), uuid("b"));
});
