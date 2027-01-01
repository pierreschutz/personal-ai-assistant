// Pure board logic: no DOM, no network (imports only the shared vault parser and formats). `now` is always passed in as ms.
import { stripFrontmatter } from "./vault.mjs";
import { ymd, MONTHS } from "./format.mjs";

const DAY = 86400000;
const TZ = "America/Los_Angeles";
const TYPES = ["Build", "Obligation", "Trip", "Upkeep"];

export function doneWhen(description) {
  if (!description) return null;
  for (const label of ["Deliverable", "Goal"]) {
    const m = description.match(new RegExp(`\\*\\*${label}:\\*\\*[ \\t]*([^\\n]*)`));
    if (m && m[1].trim()) return m[1].trim();
  }
  return null;
}

export function projectType(labels) {
  return TYPES.find((t) => (labels || []).includes(t)) ?? null;
}

export function points(labels) {
  if (projectType(labels) !== "Build") return 0;
  if (labels.includes("Big")) return 2;
  if (labels.includes("Small")) return 1;
  return 0;
}

// projects: {status, labels}[]; counts those whose status is "In Progress".
export function budget(projects) {
  const used = (projects || [])
    .filter((p) => p.status === "In Progress")
    .reduce((n, p) => n + points(p.labels), 0);
  return { used, cap: 5 }; // most points of Build projects at once
}

const excluded = (i) => i.stateType === "canceled" || i.stateType === "duplicate";

export function milestoneProgress(milestones, issues) {
  const live = (issues || []).filter((i) => !excluded(i));
  const tally = (list) => ({
    done: list.filter((i) => i.stateType === "completed").length,
    total: list.length,
  });
  const rows = [...(milestones || [])]
    .sort((a, b) => a.sortOrder - b.sortOrder)
    .map((m) => ({ name: m.name, ...tally(live.filter((i) => i.milestoneId === m.id)), next: false }));
  const first = rows.find((r) => r.done < r.total);
  if (first) first.next = true;
  const known = new Set((milestones || []).map((m) => m.id));
  const loose = live.filter((i) => !i.milestoneId || !known.has(i.milestoneId));
  if (loose.length) rows.push({ name: "No milestone", ...tally(loose), next: false });
  return rows;
}

// One ticket per In Progress project: an In Progress ticket if any, else Todo, else Backlog/Triage
// (never for Upkeep: its backlog is unscoped ideas). Within that, the first milestone with such a
// ticket, then earliest due date, then most recently updated. Tickets in an open session are skipped,
// and so are Waiting ones (blocked on someone else; an overdue check-back shows in the overdue list).
// projects: {id, type, milestones:{id, sortOrder}[], issues:{id, stateType, status, milestoneId, dueDate, updatedAt}[]}[]
const RANK = { started: 0, unstarted: 1, backlog: 2, triage: 2 };
export function nextUp(projects, busyIds) {
  const busy = new Set(busyIds || []);
  const byTicket = (a, b) =>
    RANK[a.stateType] - RANK[b.stateType] ||
    (a.dueDate || "9999").localeCompare(b.dueDate || "9999") ||
    Date.parse(b.updatedAt || 0) - Date.parse(a.updatedAt || 0);
  const out = [];
  for (const p of projects || []) {
    const open = (p.issues || []).filter((i) => i.stateType in RANK && i.status !== "Waiting" && !busy.has(i.id));
    const tier = [0, 1, 2].map((r) => open.filter((i) => RANK[i.stateType] === r));
    const pool = tier[0].length ? tier[0] : tier[1].length ? tier[1] : p.type === "Upkeep" ? [] : tier[2];
    if (!pool.length) continue;
    const ms = [...(p.milestones || [])].sort((a, b) => a.sortOrder - b.sortOrder);
    const m = ms.find((x) => pool.some((i) => i.milestoneId === x.id));
    const known = new Set(ms.map((x) => x.id));
    const group = pool.filter((i) => (m ? i.milestoneId === m.id : !known.has(i.milestoneId)));
    const pick = [...group].sort(byTicket)[0];
    out.push({ projectId: p.id, issueId: pick.id, milestoneId: m ? m.id : null, _t: pick, _p: p });
  }
  const typeOrder = (t) => ({ Obligation: 0, Trip: 1, Build: 2, Upkeep: 3 })[t] ?? 4;
  return out
    .sort((a, b) => byTicket(a._t, b._t) || typeOrder(a._p.type) - typeOrder(b._p.type))
    .map(({ _t, _p, ...r }) => r);
}

export function projectFlags(p, issues, sessions, latestUpdate, now) {
  const within = (iso, days) => iso && now - Date.parse(iso) <= days * DAY;
  const moving =
    (issues || []).some((i) => within(i.completedAt, 7)) ||
    (sessions || []).some((s) => within(s.last_activity, 7));
  const flags = [];
  // A project started this week has had no chance to move yet. A trip more than 14 days out is quiet by nature
  // (its work bunches up around the trip dates), so it isn't flagged until then.
  const tripAhead = p.type === "Trip" && p.startDate && Date.parse(p.startDate) - now > 14 * DAY;
  if (!moving && p.type !== "Upkeep" && !tripAhead && !within(p.startedAt, 7)) flags.push("quiet");
  if (p.targetDate && p.targetDate < ymd(now)) flags.push("past_target");
  const old = (iso) => iso && now - Date.parse(iso) >= 30 * DAY;
  if (latestUpdate ? old(latestUpdate.createdAt) : old(p.startedAt)) flags.push("stale_update");
  return { moving: !!moving, flags };
}

export function groupSessions(rows) {
  const out = { open: [], interrupted: [], no_handoff: [], journal: [], skipped: [], handoff: [] };
  for (const r of rows || []) if (out[r.state]) out[r.state].push(r);
  for (const k in out) out[k].sort((a, b) => Date.parse(b.last_activity) - Date.parse(a.last_activity));
  return out;
}

// The Mac's health check (scripts/health_check.py), carried by the session snapshot. "stopped": the snapshot is newer than
// the last check by 30 min, so the Mac is awake and syncing but nothing is being checked.
export function healthStatus(snap) {
  const h = snap?.health;
  if (!h) return { state: "unknown", problems: [] };
  const problems = h.problems || [];
  if (Date.parse(snap.generated_at) - Date.parse(h.checked_at) > 30 * 60000) return { state: "stopped", problems };
  return { state: problems.length ? "broken" : "ok", problems };
}

export function snapshotStale(generatedAt, now) {
  return now - Date.parse(generatedAt) > 30 * 60000;
}

const fmt = (iso, withTime) => {
  if (!Number.isFinite(Date.parse(iso))) return "—";
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      timeZone: TZ, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(Date.parse(iso)).map((x) => [x.type, x.value]));
  const d = `${p.month} ${p.day}`;
  return withTime ? `${d} ${p.hour}:${p.minute}` : d;
};

export function sessionLabel(row, issuesById) {
  const when = row.started_at || row.last_activity || row.handoff_at;
  if (row.private) return `Private session · ${fmt(when, false)}`;
  if (row.ticket) {
    const issue = issuesById && issuesById.get(row.ticket);
    return issue ? `${row.ticket} · ${issue.title}` : row.ticket;
  }
  return row.title || `Untitled · ${fmt(when, true)}`;
}


export function journalSections(text, sid) {
  const head = /^\*\*Session:\*\*[ \t]*`/;
  const isSession = (l) => { const t = l.trim(); const m = t.match(head); return !!m && t.startsWith(sid + "`", m[0].length); };
  const out = [];
  let cur = null, fence = false;
  const flush = () => {
    if (cur && cur.some(isSession)) out.push(cur.join("\n").replace(/\s+$/, ""));
    cur = null;
  };
  for (const line of String(text || "").split("\n")) {
    if (line.startsWith("```")) fence = !fence;
    else if (!fence && (line.startsWith("### ") || line.startsWith("## "))) {
      flush();
      if (line.startsWith("### ")) cur = [];
    }
    if (cur) cur.push(line);
  }
  flush();
  return out;
}

const FM = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;

// A journal path from the snapshot: an entry file (notes/journal/<day>/<file>.md) is one session's
// entry, shown whole without its frontmatter; a legacy day file shows the session's ### sections.
export function journalPathSections(path, text, sid) {
  if (!/^notes\/journal\/\d{4}-\d{2}-\d{2}\/[^/]+\.md$/i.test(path || "")) return journalSections(text, sid);
  const body = String(text || "").replace(FM, "").trim();
  return body ? [body] : [];
}

// Trailing 12 hex chars of a Linear project URL; mirrors LINEAR_PROJECT_RE in session-sync/sync.py.
export function projectKey(url) {
  const m = /linear\.app\/[\w-]+\/project\/[\w-]*?-?([0-9a-f]{12})\b/.exec(url || "");
  return m ? m[1] : null;
}

// Tickets tab. issues: {id, title, status, statusType, project, updatedAt}[].
// Active = started (In Progress, In Review…) or unstarted (Todo, Waiting); Backlog only shows through search.
const STATUS_ORDER = ["In Progress", "In Review"];
const UNSTARTED_ORDER = ["Todo", "Waiting"];
export function activeGroups(issues) {
  const live = (issues || []).filter((i) => i.statusType === "started" || i.statusType === "unstarted");
  const rank = (i) => i.statusType === "unstarted" ? 90 + (UNSTARTED_ORDER.indexOf(i.status) + 1 || 9)
    : (STATUS_ORDER.indexOf(i.status) + 1 || 50);
  const groups = new Map();
  for (const i of [...live].sort((a, b) => rank(a) - rank(b) || Date.parse(b.updatedAt || 0) - Date.parse(a.updatedAt || 0))) {
    const k = i.status || i.statusType;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(i);
  }
  return [...groups].map(([name, list]) => ({ name, list }));
}

// Every whitespace-separated word of q appears in the ticket's id, title, project or labels.
export function ticketMatches(issue, q) {
  const words = (q || "").toLowerCase().split(/\s+/).filter(Boolean);
  const hay = `${issue.id || ""} ${issue.title || ""} ${issue.project || ""} ${(issue.labels || []).join(" ")}`.toLowerCase();
  return words.every((w) => hay.includes(w));
}

// ---------- Tickets tab grouping (group by project / status / due, label filter) ----------
// Linear's issue labels come in two kinds: lowercase areas (life, finance, build…) and capitalised kinds.
const KINDS = ["Feature", "Improvement", "Bug", "Chore"];
export const isKindLabel = (l) => KINDS.includes(l);
// Linear priority {value, name} or a number: 1 Urgent … 4 Low; 0/none sorts after Low.
export const priorityValue = (p) => { const v = typeof p === "object" && p ? p.value : p; return v >= 1 && v <= 4 ? v : 5; };
const isLive = (i) => i.statusType === "started" || i.statusType === "unstarted";

// Days from today (YYYY-MM-DD) to a due date, with a bucket and a short label; null without a due date.
export function dueInfo(dueDate, today) {
  if (!dueDate) return null;
  const days = Math.round((Date.parse(`${dueDate}T12:00:00Z`) - Date.parse(`${today}T12:00:00Z`)) / DAY);
  const bucket = days < 0 ? "overdue" : days <= 7 ? "week" : "later";
  const d = new Date(`${dueDate}T12:00:00Z`);
  const date = d.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC",
    ...(dueDate.slice(0, 4) !== today.slice(0, 4) ? { year: "numeric" } : {}) });
  const text = days < 0 ? `overdue ${-days}d` : days === 0 ? "due today" : days === 1 ? "due tomorrow"
    : days <= 7 ? `due in ${days}d` : `due ${date}`;
  return { days, bucket, text, date };
}

// In Progress, then overdue, then nearest due date, then priority, then most recently updated.
export function ticketOrder(today) {
  const due = (i) => i.dueDate || "9999-12-31";
  return (a, b) => (a.statusType === "started" ? 0 : 1) - (b.statusType === "started" ? 0 : 1)
    || (a.dueDate && a.dueDate < today ? 0 : 1) - (b.dueDate && b.dueDate < today ? 0 : 1)
    || due(a).localeCompare(due(b))
    || priorityValue(a.priority) - priorityValue(b.priority)
    || Date.parse(b.updatedAt || 0) - Date.parse(a.updatedAt || 0);
}

const DUE_GROUPS = [["overdue", "Overdue"], ["week", "Due in the next 7 days"], ["later", "Due later"], ["none", "No due date"]];
// issues: active tickets; by: "project" | "status" | "due" | "label"; projects: {id, name, status:{type}, type}[] from Linear.
// groups: label → label group (labelGroups), orders "label" groups like the label filter.
// → {key, name, list, project, group}[]; project is the Linear project for "project" groups when it is known.
// "label": one group per label, so a ticket with several labels appears under each; unlabelled tickets last.
export function ticketGroups(issues, by, { projects = [], today, groups: lg = new Map() }) {
  const live = (issues || []).filter(isLive), order = ticketOrder(today);
  if (by === "status") return activeGroups(live).map((g) => ({ key: g.name, name: g.name, list: g.list.sort(order), project: null }));
  if (by === "label") {
    const none = live.filter((i) => !(i.labels || []).length).sort(order);
    return labelCounts(live, lg)
      .map((c) => ({ key: c.label, name: c.label, group: c.group, list: live.filter((i) => (i.labels || []).includes(c.label)).sort(order), project: null }))
      .concat(none.length ? [{ key: "none", name: "No labels", group: null, list: none, project: null }] : []);
  }
  if (by === "due") {
    const b = (i) => dueInfo(i.dueDate, today)?.bucket || "none";
    return DUE_GROUPS.map(([key, name]) => ({ key, name, list: live.filter((i) => b(i) === key).sort(order), project: null }))
      .filter((g) => g.list.length);
  }
  const byName = new Map(projects.map((p) => [p.name, p]));
  const groups = new Map();
  for (const i of live) {
    const k = i.project || "";
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(i);
  }
  const rank = (k) => {
    if (!k) return 99;
    const p = byName.get(k);
    if (p?.status?.type === "started") return [...TYPES, null].indexOf(p.type ?? null);
    return 10;
  };
  const started = (l) => l.some((i) => i.statusType === "started") ? 0 : 1;
  return [...groups].sort(([a, la], [b, lb]) => rank(a) - rank(b) || started(la) - started(lb) || a.localeCompare(b))
    .map(([k, list]) => ({ key: k || "none", name: k || "No project", list: list.sort(order), project: byName.get(k) || null }));
}

// Label → group name ("Track", "System", "Area", "Kind") from Linear's list_issue_labels (includeGroups). Accepts the
// array or the {labels: [...]} payload; missing input → empty Map, and every function below then falls back to ungrouped.
export function labelGroups(list) {
  const arr = Array.isArray(list) ? list : Array.isArray(list?.labels) ? list.labels : [];
  const m = new Map();
  for (const l of arr) if (l && l.name && !l.isGroup && l.parent) m.set(l.name, typeof l.parent === "string" ? l.parent : l.parent.name);
  return m;
}
const GROUP_ORDER = ["Track", "System", "Area", "Kind"];
const groupRank = (g) => (g ? (GROUP_ORDER.indexOf(g) + 1 || GROUP_ORDER.length + 1) : GROUP_ORDER.length + 2);

// Label → count over active tickets. Without groups: areas first, then kinds, each most-used first.
// With groups: Track, System, Area, Kind, other groups, ungrouped; most-used first within each.
export function labelCounts(issues, groups = new Map()) {
  const n = new Map();
  for (const i of (issues || []).filter(isLive)) for (const l of i.labels || []) n.set(l, (n.get(l) || 0) + 1);
  const rows = [...n].map(([label, count]) => ({label, count, kind: isKindLabel(label), group: groups.get(label) || null}));
  return groups.size
    ? rows.sort((a, b) => groupRank(a.group) - groupRank(b.group) || b.count - a.count || a.label.localeCompare(b.label))
    : rows.sort((a, b) => a.kind - b.kind || b.count - a.count || a.label.localeCompare(b.label));
}
// No label selected → pass. Without groups: any selected label. With groups: any selected value within each group,
// and every group that has a selection (ungrouped selections count as one group of their own).
export function labelMatches(issue, selected, groups = new Map()) {
  if (!selected?.length) return true;
  const have = issue.labels || [];
  if (!groups.size) return have.some((l) => selected.includes(l));
  const byGroup = new Map();
  for (const l of selected) { const g = groups.get(l) || ""; byGroup.set(g, [...(byGroup.get(g) || []), l]); }
  return [...byGroup.values()].every((ls) => ls.some((l) => have.includes(l)));
}
// Required groups a ticket lacks: Track always; System + Kind on build; Area on life. [] when groups are unknown.
export function missingGroups(issue, groups) {
  if (!groups?.size) return [];
  const has = new Set((issue.labels || []).map((l) => groups.get(l)).filter(Boolean));
  const track = (issue.labels || []).find((l) => groups.get(l) === "Track");
  if (!track) return ["Track"];
  if (track === "build") return ["System", "Kind"].filter((g) => !has.has(g));
  if (track === "life") return has.has("Area") ? [] : ["Area"];
  return [];
}

// Header counts for the active list.
export function ticketSummary(issues, today) {
  const live = (issues || []).filter(isLive);
  const b = (i) => dueInfo(i.dueDate, today)?.bucket;
  return { total: live.length, started: live.filter((i) => i.statusType === "started").length,
    overdue: live.filter((i) => b(i) === "overdue").length, week: live.filter((i) => b(i) === "week").length,
    noProject: live.filter((i) => !i.project).length };
}

// "PS-12", "ps 12" or "12" → "PS-12"; anything else → null.
export function ticketIdQuery(q) {
  const m = (q || "").trim().match(/^(?:ps[-\s]?)?(\d{1,5})$/i);
  return m ? `PS-${m[1]}` : null;
}

// ---------- Goals tab: vault/planning/goals/YYYY.md and YYYY-QN.md ----------


// Table cells: a relative link ("[Q4](2026-Q4.md#x)") keeps its label only.
const cellText = (c) => c.trim().replace(/\[([^\]]+)\]\((?!https?:)[^)\s]*\)/g, "$1");

// Markdown → frontmatter fields + every table, tagged with the ## and ### headings above it.
// Rows are objects keyed by header; a row whose first cell is "—" is kept (the cutline row).
export function parseGoalsDoc(text) {
  const src = String(text || "");
  const fm = {};
  const m = src.match(FM);
  if (m) for (const l of m[1].split(/\r?\n/)) { const kv = l.match(/^(\w+):\s*(.*)$/); if (kv && kv[2]) fm[kv[1]] = kv[2].trim(); }
  const tables = [];
  let h2 = "", h3 = "", cur = null;
  const split = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map(cellText);
  for (const line of stripFrontmatter(src).split(/\r?\n/)) {
    const h = line.match(/^(#{2,3})\s+(.*)/);
    if (h) { if (h[1] === "##") { h2 = h[2].trim(); h3 = ""; } else h3 = h[2].trim(); cur = null; continue; }
    if (!line.trim().startsWith("|")) { cur = null; continue; }
    const cells = split(line);
    if (!cur) { cur = {h2, h3, headers: cells, rows: []}; tables.push(cur); continue; }
    if (cells.every((c) => /^:?-{3,}:?$/.test(c))) continue;
    cur.rows.push(Object.fromEntries(cur.headers.map((k, i) => [k, cells[i] ?? ""])));
  }
  return {fm, tables};
}

// Status cell → {key, label, cls}. Keys follow the goals files' legend.
const GOAL_STATUS = [
  ["🟢", "done", "Achieved", "ok"], ["🟡", "track", "On track", "ok"], ["🟠", "partial", "Partial", "warn"],
  ["🔴", "missed", "Missed", "bad"], ["❌", "dropped", "Abandoned", "bad"], ["↪", "moved", "Moved", ""],
  ["⬜", "open", "Not reviewed", ""],
];
export function goalStatus(cell) {
  const s = String(cell || "");
  const hit = GOAL_STATUS.find(([e]) => s.includes(e));
  return hit ? {key: hit[1], label: hit[2], cls: hit[3]} : {key: "open", label: s.trim() || "Not reviewed", cls: ""};
}

// Counts per status key, in legend order, zeros dropped.
export function goalTally(rows) {
  const n = {};
  for (const r of rows || []) { const k = goalStatus(r.Status).key; n[k] = (n[k] || 0) + 1; }
  return GOAL_STATUS.filter(([, k]) => n[k]).map(([, k, label, cls]) => ({key: k, label, cls, n: n[k]}));
}

// File names in planning/goals/ → the current year, the current quarter, and past years (newest first).
// now: ms. Falls back to the computed names when the listing is empty.
export function goalFiles(names, now) {
  const d = new Date(now), y = d.getUTCFullYear(), q = Math.floor(d.getUTCMonth() / 3) + 1;
  const set = new Set((names || []).filter((n) => /^\d{4}(-Q[1-4])?\.md$/.test(n)));
  const year = `${y}.md`, quarter = `${y}-Q${q}.md`;
  const past = [...set].filter((n) => /^\d{4}\.md$/.test(n) && n < year).sort().reverse();
  return {year: !set.size || set.has(year) ? year : null, quarter: !set.size || set.has(quarter) ? quarter : null, past};
}


// ---- Build vs life ----
const TRACKS = ["build", "life"];
const monthPT = (t) => new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit" }).format(new Date(t));
// Completed tickets (not canceled) by Pacific completedAt month: this month and last month, build vs life.
// A ticket without a Track label is counted as untracked, never guessed. now: ms.
export function trackRatio(issues, now) {
  const cur = monthPT(now), [y, m] = cur.split("-").map(Number);
  const prev = m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, "0")}`;
  const blank = (month) => ({ month, build: 0, life: 0, untracked: 0, untrackedIds: [] });
  const out = { this: blank(cur), last: blank(prev) }, seen = new Set();
  for (const i of issues || []) {
    if (i.statusType !== "completed" || !i.completedAt || seen.has(i.id)) continue;
    seen.add(i.id);
    const k = monthPT(i.completedAt), b = k === cur ? out.this : k === prev ? out.last : null;
    if (!b) continue;
    const t = TRACKS.find((x) => (i.labels || []).includes(x));
    if (t) b[t]++; else { b.untracked++; b.untrackedIds.push(i.id); }
  }
  for (const b of [out.this, out.last]) { const n = b.build + b.life; b.lifePct = n ? Math.round((100 * b.life) / n) : null; }
  return out;
}

// ---- Goal deadlines ----
// A date only counts after a deadline cue: "by Nov 7", "before Nov 9", "by mid-Nov", "week of Nov 9", "first week of January".
const DEADLINE = /\b(?:(?:[Bb]y|[Bb]efore|[Dd]ue)\s+(?:(mid|early|late)[- ])?|((?:[Ff]irst )?[Ww]eek of)\s+)(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?(?:\s+(\d{1,2})\b)?/g;
const PART_DAY = { early: 7, mid: 15, late: 25 };
// Parsed quarter goals file → dated deadlines {goal, area, date, text, tickets}, by date. Reads the
// Done-by and Forcing-function cells of "Above the line" and the last column of "All goals by area";
// struck-through goals are skipped, and a goal+date seen twice keeps its first (above-the-line) wording.
export function goalDeadlines(doc, fileName) {
  const fq = String(fileName || "").match(/^(\d{4})-Q([1-4])/);
  if (!fq) return [];
  const year = Number(fq[1]), start = (Number(fq[2]) - 1) * 3;
  const out = [], seen = new Set();
  for (const t of doc?.tables || []) {
    const cols = t.h2 === "Above the line" ? t.headers.filter((h) => /^Done by/i.test(h) || h === "Forcing function")
      : /^All goals/i.test(t.h2) ? t.headers.slice(-1) : [];
    if (!cols.length || !t.headers.includes("Goal")) continue;
    const area = (t.h3 || "").replace(/\s*\([^)]*\)\s*$/, "");
    for (const r of t.rows) {
      const raw = (r.Goal || "").trim();
      if (!raw || raw.startsWith("~~")) continue;
      const goal = raw.replace(/\*\*/g, "").trim();
      const tickets = [...new Set(Object.values(r).join(" ").match(/PS-\d+/g) || [])];
      for (const c of cols) for (const seg of String(r[c] || "").split(/;\s*/)) {
        for (const m of seg.matchAll(DEADLINE)) {
          const [, part, week, mon, dayStr] = m;
          const day = dayStr ? Number(dayStr) : part ? PART_DAY[part] : week && /^first/i.test(week) ? 7 : null;
          if (!day) continue;
          const mi = MONTHS.indexOf(mon), y = mi < start ? year + 1 : year;
          const date = `${y}-${String(mi + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
          const key = `${goal.toLowerCase()}|${date}`;
          if (seen.has(key)) continue;
          seen.add(key);
          out.push({ goal, area, date, text: seg.trim(), tickets });
        }
      }
    }
  }
  return out.map((x, i) => [x, i]).sort(([a, i], [b, j]) => a.date.localeCompare(b.date) || i - j).map(([x]) => x);
}

const BOARD_PROJECT = /^P-[A-Z]+-\d+$/;
const BOARD_URL = /^https:\/\/claude\.ai\/artifact\/[\w-]+$/;
const BOARD_MODULE = /^[a-z0-9-]+$/;
const BOARD_DATA = /^projects\/[\w./-]+\.json$/;

// Parses boards.json into a Map keyed by project id; throws one "boards.json: " Error listing every problem.
export function parseBoards(text) {
  let doc;
  try { doc = JSON.parse(text); } catch (e) { throw new Error(`boards.json: ${e.message}`); }
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) throw new Error("boards.json: not an object");
  const show = (v) => typeof v === "string" ? v : JSON.stringify(v);
  if (doc.schema !== 1) throw new Error(`boards.json: schema ${typeof doc.schema === "string" ? JSON.stringify(doc.schema) : show(doc.schema)} is not supported (expected 1)`);
  if (!Array.isArray(doc.boards)) throw new Error("boards.json: boards is not a list");
  const ok = (re, v) => typeof v === "string" && re.test(v);
  const problems = [];
  const boards = new Map();
  const seen = new Set();
  doc.boards.forEach((e, idx) => {
    const at = `entry ${idx + 1}`;
    if (!e || typeof e !== "object" || Array.isArray(e)) return problems.push(`${at} is not an object`);
    if (!ok(BOARD_PROJECT, e.project)) problems.push(`${at}: project ${JSON.stringify(e.project)} is not a project id`);
    else if (seen.has(e.project)) problems.push(`${at}: duplicate project ${e.project}`);
    if (ok(BOARD_PROJECT, e.project)) seen.add(e.project);
    const before = problems.length;
    if (e.kind === "link") {
      if (typeof e.label !== "string" || !e.label.trim()) problems.push(`${at}: label is missing`);
      if (!ok(BOARD_URL, e.url)) problems.push(`${at}: url is not a claude.ai artifact link`);
      if (problems.length === before && ok(BOARD_PROJECT, e.project)) boards.set(e.project, {project: e.project, kind: "link", label: e.label, url: e.url});
    } else if (e.kind === "inpage") {
      if (!ok(BOARD_MODULE, e.module)) problems.push(`${at}: module is not a module name`);
      if (!ok(BOARD_DATA, e.data) || e.data.includes("..")) problems.push(`${at}: data is not a projects/ json path`);
      if (problems.length === before && ok(BOARD_PROJECT, e.project)) boards.set(e.project, {project: e.project, kind: "inpage", module: e.module, data: e.data});
    } else problems.push(`${at}: kind ${show(e.kind)} is not link or inpage`);
  });
  if (problems.length) throw new Error(`boards.json: ${problems.join("; ")}`);
  return boards;
}

// What a project page shows for its registry entry: "board" or "tickets", or null for a page with no in-page board.
// saved: the last choice in this browser; ready: false once the board's module failed.
export function boardView(entry, saved, ready) {
  if (entry?.kind !== "inpage") return null;
  if (!ready) return "tickets";
  return saved === "tickets" ? "tickets" : "board";
}
