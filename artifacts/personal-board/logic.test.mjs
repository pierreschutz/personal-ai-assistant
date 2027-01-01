import test from "node:test";
import assert from "node:assert/strict";
import {
  doneWhen, projectType, points, budget, milestoneProgress, nextUp, projectFlags, groupSessions, healthStatus, snapshotStale, sessionLabel,
  journalSections, journalPathSections, projectKey, activeGroups, ticketMatches, ticketIdQuery, dueInfo, ticketOrder, ticketGroups,
  labelGroups, labelCounts, labelMatches, missingGroups, ticketSummary, priorityValue,
  parseGoalsDoc, goalStatus, goalTally, goalFiles, goalDeadlines, trackRatio, parseBoards, boardView,
} from "./logic.mjs";

const DAY = 86400000, NOW = Date.parse("2027-01-27T20:00:00Z"), TODAY = "2027-01-27";
const ago = (days) => new Date(NOW - days * DAY).toISOString();

// ---------- projects ----------
test("doneWhen: the Deliverable line, else the Goal line", () => {
  assert.equal(doneWhen("**Goal:** ride more\n**Deliverable:** two bikes on the wall"), "two bikes on the wall");
  assert.equal(doneWhen("**Goal:** ride more"), "ride more");
  assert.equal(doneWhen("no label"), null);
  assert.equal(doneWhen(null), null);
});

test("budget: a big build is 2 points, a small one 1, and only what is In Progress counts", () => {
  assert.equal(projectType(["Big", "Build"]), "Build");
  assert.equal(projectType(["x"]), null);
  assert.deepEqual([["Build", "Big"], ["Build", "Small"], ["Build"], ["Trip", "Big"]].map(points), [2, 1, 0, 0]);
  assert.equal(budget([{ status: "In Progress", labels: ["Build", "Big"] }, { status: "Paused", labels: ["Build", "Small"] }]).used, 2);
});

test("milestoneProgress: in order, canceled tickets left out, the first unfinished one is next", () => {
  const issues = [["a", "completed"], ["a", "canceled"], ["b", "started"], ["gone", "backlog"]].map(([milestoneId, stateType]) => ({ milestoneId, stateType }));
  const rows = milestoneProgress([{ id: "b", name: "B", sortOrder: 2 }, { id: "a", name: "A", sortOrder: 1 }], issues);
  assert.deepEqual(rows, [{ name: "A", done: 1, total: 1, next: false }, { name: "B", done: 0, total: 1, next: true }, { name: "No milestone", done: 0, total: 1, next: false }]);
});

test("nextUp: one ticket a project; started first, never one that is waiting or already open in a session", () => {
  const t = (id, stateType, extra = {}) => ({ id, stateType, status: stateType, milestoneId: null, dueDate: null, updatedAt: ago(1), ...extra });
  const pick = (issues, type = "Build", busy = []) => nextUp([{ id: "p", type, milestones: [], issues }], busy).map((x) => x.issueId);
  assert.deepEqual(pick([t("todo", "unstarted"), t("doing", "started")]), ["doing"]);
  assert.deepEqual(pick([t("todo", "unstarted"), t("doing", "started")], "Build", ["doing"]), ["todo"]);
  assert.deepEqual(pick([t("wait", "unstarted", { status: "Waiting" }), t("idea", "backlog")]), ["idea"]);
  assert.deepEqual(pick([t("idea", "backlog")], "Upkeep"), []);
  assert.deepEqual(pick([t("later", "unstarted", { dueDate: "2027-02-09" }), t("soon", "unstarted", { dueDate: "2027-02-01" })]), ["soon"]);
});

test("projectFlags: quiet, past its target, no recent update; not for upkeep, a new project or a trip far ahead", () => {
  const flags = (p, done = null, update = { createdAt: ago(2) }) => projectFlags({ type: "Build", startedAt: ago(60), ...p }, done == null ? [] : [{ completedAt: ago(done) }], [], update, NOW).flags;
  assert.deepEqual(flags({}), ["quiet"]);
  assert.deepEqual(flags({}, 3), []);
  assert.deepEqual(flags({ targetDate: "2027-01-26" }, 3), ["past_target"]);
  assert.deepEqual(flags({}, 3, { createdAt: ago(31) }), ["stale_update"]);
  assert.deepEqual(flags({ type: "Upkeep" }), []);
  assert.deepEqual(flags({ startedAt: ago(3) }), []);
  assert.deepEqual(flags({ type: "Trip", startDate: "2027-03-20" }), []);
  assert.deepEqual(flags({ type: "Trip", startDate: "2027-02-05" }), ["quiet"]);
});

// ---------- sessions ----------
test("sessions are grouped by state, newest first; a snapshot is old after 30 minutes", () => {
  const g = groupSessions([{ id: 1, state: "open", last_activity: ago(2) }, { id: 2, state: "open", last_activity: ago(1) }, { id: 3, state: "new kind" }]);
  assert.deepEqual(g.open.map((r) => r.id), [2, 1]);
  assert.equal(snapshotStale(new Date(NOW - 29 * 60000).toISOString(), NOW), false);
  assert.equal(snapshotStale(new Date(NOW - 31 * 60000).toISOString(), NOW), true);
});

test("healthStatus: unknown without a check, and stopped when the last one is 30 minutes older than the snapshot", () => {
  const health = (checked_at, problems = []) => healthStatus({ generated_at: ago(0), health: { checked_at, problems } }).state;
  assert.equal(healthStatus({ generated_at: ago(0) }).state, "unknown");
  assert.deepEqual([health(ago(0.01)), health(ago(0.01), [{ title: "x" }]), health(ago(1))], ["ok", "broken", "stopped"]);
});

test("sessionLabel never shows a private session's title", () => {
  const started_at = "2027-01-22T20:00:00Z";
  assert.equal(sessionLabel({ private: true, title: "a secret", ticket: "PS-1", started_at }), "Private session · Jan 22");
  assert.equal(sessionLabel({ ticket: "PS-1", started_at }, new Map([["PS-1", { title: "Ski wax" }]])), "PS-1 · Ski wax");
  assert.equal(sessionLabel({ ticket: "PS-2", started_at }, new Map()), "PS-2");
  assert.equal(sessionLabel({ started_at }), "Untitled · Jan 22 12:00");
});

test("a session's part of the journal: a whole entry file, or its own sections of a day file", () => {
  const day = "## Morning\n### One\n**Session:** `aaaa`\ntext\n```\n### not a heading\n```\n### Two\n**Session:** `bbbb`\nother";
  assert.deepEqual(journalSections(day, "aaaa"), ["### One\n**Session:** `aaaa`\ntext\n```\n### not a heading\n```"]);
  assert.deepEqual(journalSections(day, "aaa"), []);
  assert.deepEqual(journalPathSections("notes/journal/2027-01-26/0930-aaaa.md", "---\na: 1\n---\n### One\ntext\n", "zzzz"), ["### One\ntext"]);
});

test("projectKey: the code at the end of a project's address", () => {
  const address = ["https://linear.app", "x", "project", "trip-app-0123456789ab"].join("/");
  assert.equal(projectKey(address), "0123456789ab");
  assert.equal(projectKey(`${address}/overview`), "0123456789ab");
  assert.equal(projectKey("https://example.com/trip-app-0123456789ab"), null);
});

// ---------- tickets ----------
const ticket = (id, statusType, extra = {}) => ({ id, title: id, statusType, status: { started: "In Progress", unstarted: "Todo", completed: "Done" }[statusType], labels: [], priority: 0, updatedAt: ago(1), ...extra });

test("dueInfo", () => {
  const text = (due) => dueInfo(due, TODAY)?.text;
  assert.deepEqual(["2027-01-25", "2027-01-27", "2027-01-28", "2027-02-03", "2027-02-04", "2028-01-27", null].map(text),
    ["overdue 2d", "due today", "due tomorrow", "due in 7d", "due Feb 4", "due Jan 27, 2028", undefined]);
});

test("ticket order: in progress, overdue, nearest date, priority, newest", () => {
  const list = [ticket("none", "unstarted"), ticket("low", "unstarted", { priority: 4 }), ticket("soon", "unstarted", { dueDate: "2027-02-01" }),
    ticket("late", "unstarted", { dueDate: "2027-01-20" }), ticket("doing", "started")];
  assert.deepEqual(list.sort(ticketOrder(TODAY)).map((i) => i.id), ["doing", "late", "soon", "low", "none"]);
  assert.deepEqual([0, 1, { value: 2, name: "High" }, null].map(priorityValue), [5, 1, 2, 5]);
});

test("ticket groups: by project, status, date and label; only open tickets", () => {
  const list = [ticket("a", "started", { project: "App", labels: ["build", "Bug"] }), ticket("b", "unstarted", { dueDate: "2027-01-20", labels: ["life"] }),
    ticket("c", "unstarted", { status: "Waiting", project: "Old" }), ticket("d", "completed")];
  const groups = (by) => ticketGroups(list, by, { today: TODAY, projects: [{ id: "P-PS-1", name: "App", type: "Build", status: { type: "started" } }] }).map((g) => [g.name, g.list.map((i) => i.id).join()]);
  assert.deepEqual(groups("project"), [["App", "a"], ["Old", "c"], ["No project", "b"]]);
  assert.deepEqual(groups("status"), [["In Progress", "a"], ["Todo", "b"], ["Waiting", "c"]]);
  assert.deepEqual(groups("due"), [["Overdue", "b"], ["No due date", "a,c"]]);
  assert.deepEqual(groups("label"), [["build", "a"], ["life", "b"], ["Bug", "a"], ["No labels", "c"]]);
  assert.deepEqual(activeGroups(list).map((g) => g.name), ["In Progress", "Todo", "Waiting"]);
  assert.deepEqual(ticketSummary(list, TODAY), { total: 3, started: 1, overdue: 1, week: 0, noProject: 1 });
});

test("labels: groups from Linear, filters within and across groups, and what a ticket misses", () => {
  const groups = labelGroups({ labels: [{ name: "Track", isGroup: true }, { name: "build", parent: "Track" }, { name: "life", parent: { name: "Track" } }, { name: "bob", parent: "System" },
    { name: "Bug", parent: "Kind" }, { name: "home", parent: "Area" }, { name: "idea" }] });
  assert.deepEqual([groups.get("life"), groups.has("Track"), groups.has("idea")], ["Track", false, false]);
  const has = (...labels) => ({ labels });
  assert.equal(labelMatches(has("build", "Bug"), ["build", "life", "Bug"], groups), true);
  assert.equal(labelMatches(has("build"), ["build", "Bug"], groups), false);
  assert.equal(labelMatches(has("build"), [], groups), true);
  assert.deepEqual([has(), has("build", "Bug"), has("life"), has("life", "home")].map((i) => missingGroups(i, groups)), [["Track"], ["System"], ["Area"], []]);
  const counts = labelCounts([ticket("a", "started", { labels: ["Bug", "build", "idea"] }), ticket("b", "started", { labels: ["build"] })], groups);
  assert.deepEqual(counts.map((c) => `${c.label} ${c.count}`), ["build 2", "Bug 1", "idea 1"]);
});

test("search: every word, anywhere in the ticket; a number means its id", () => {
  const i = ticket("PS-7", "started", { title: "Fix the tap", project: "Home", labels: ["life"] });
  assert.deepEqual(["tap home", "LIFE", "ps-7", "tap roof", ""].map((q) => ticketMatches(i, q)), [true, true, true, false, true]);
  assert.deepEqual(["12", "ps 12", "PS-12", "tap 12"].map(ticketIdQuery), ["PS-12", "PS-12", "PS-12", null]);
});

test("trackRatio: closed tickets of this month and last, in Los Angeles time", () => {
  const done = (id, completedAt, ...labels) => ({ id, statusType: "completed", completedAt, labels });
  const r = trackRatio([done("a", "2027-01-05T12:00:00Z", "build"), done("b", "2027-01-06T12:00:00Z", "life"), done("c", "2027-01-07T12:00:00Z"),
    done("d", "2027-01-01T02:00:00Z", "life"), done("a", "2027-01-05T12:00:00Z", "build")], NOW);
  assert.deepEqual([r.this.month, r.this.build, r.this.life, r.this.lifePct, r.this.untrackedIds], ["2027-01", 1, 1, 50, ["c"]]);
  assert.deepEqual([r.last.month, r.last.life], ["2026-12", 1]);
});

// ---------- goals ----------
const GOALS = `---
title: 2027 Q1 Goals
---
## Above the line
### Health (2 h a week)
| Goal | Done by | Forcing function |
|---|---|---|
| Run 6 miles (PS-9) | 5 miles by Feb 6; 6 miles by mid-March | The week of Jan 11 is planned |
| ~~Swim~~ | by Feb 1 | |
## Other
| Goal | Status |
|---|---|
| Ski | 🟢 |
| Read | ❌ late |
| Draw | maybe |
`;

test("a goals file: its tables, and the dates named after a word such as `by`", () => {
  const doc = parseGoalsDoc(GOALS);
  assert.equal(doc.fm.title, "2027 Q1 Goals");
  assert.deepEqual(doc.tables.map((t) => [t.h2, t.rows.length]), [["Above the line", 2], ["Other", 3]]);
  assert.deepEqual(goalDeadlines(doc, "2027-Q1.md").map((d) => [d.date, d.goal, d.area, d.tickets.join()]), [
    ["2027-01-11", "Run 6 miles (PS-9)", "Health", "PS-9"], ["2027-02-06", "Run 6 miles (PS-9)", "Health", "PS-9"], ["2027-03-15", "Run 6 miles (PS-9)", "Health", "PS-9"]]);
  assert.deepEqual(goalDeadlines(doc, "notes.md"), []);
});

test("goal status and counts", () => {
  assert.deepEqual(goalStatus("🟢 yes"), { key: "done", label: "Achieved", cls: "ok" });
  assert.equal(goalStatus("").label, "Not reviewed");
  assert.deepEqual(goalTally(parseGoalsDoc(GOALS).tables[1].rows).map((t) => [t.key, t.n]), [["done", 1], ["dropped", 1], ["open", 1]]);
});

test("goalFiles: this quarter, this year, and past years", () => {
  assert.deepEqual(goalFiles(["2027.md", "2027-Q1.md", "2026.md", "2025.md", "README.md"], NOW), { year: "2027.md", quarter: "2027-Q1.md", past: ["2026.md", "2025.md"] });
  assert.equal(goalFiles(["2026.md"], NOW).quarter, null);
});

// ---------- a project's own board ----------
test("parseBoards: in-page boards and links; every problem is named", () => {
  const read = (...boards) => parseBoards(JSON.stringify({ schema: 1, boards }));
  const page = { project: "P-PS-1", kind: "inpage", module: "my-project", data: "projects/trip-app/board.json" };
  assert.deepEqual(read(page).get("P-PS-1"), page);
  assert.throws(() => read(page, page), /entry 2: duplicate project P-PS-1/);
  assert.throws(() => read({ ...page, module: "../x", data: "projects/../x.json" }), /module is not a module name.*data is not a projects/);
  assert.throws(() => read({ project: "P-PS-1", kind: "link", label: "x", url: "https://example.com" }), /url is not a claude.ai artifact link/);
  assert.throws(() => parseBoards("nope"), /^Error: boards.json: /);
  assert.deepEqual([boardView(page, undefined, true), boardView(page, "tickets", true), boardView(page, "board", false), boardView(null, "board", true)], ["board", "tickets", "tickets", null]);
});
