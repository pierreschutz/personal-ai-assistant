// The Task Board's project boards. The registry: the list that links a Linear project to a custom board, from a
// boards.json published beside the page, else from the vault through a connector watch. The host (createHost): loads,
// watches and paints one in-page board. State and markup only, no timers, storage or fetch: the page passes in the
// fetch, the watch, the slot and the redraw. Tested in project-boards.test.mjs.
import { parseBoards } from "./logic.mjs";
import { fileText } from "./vault.mjs";
import { isNotFound, DENIALS, errText, parseKey, payloadOf } from "./connectors.mjs";
import { html, raw } from "./html.mjs";
import { ymd, fmtDateY } from "./format.mjs";

// What a board module (pb-<name>.mjs, default export) provides; `load` in createHost refuses one without these.
//   id         string; the board paints inside <div class="pb-<id>"> and css is scoped to that class
//   css        string; the module's styles
//   tabs       [[tabId, label], …]; the inner tabs, the first is the default
//   parse      (text, now) → data; validates the data file, throws one Error listing every problem
//   ticketIds  (data) → PS ids the data names; the host reads their Linear status
//   build      ({data, today}) → model; every number and status the views show (today is "YYYY-MM-DD")
//   headline   (model) → string | null; the one line on the Projects row
//   summary    (model) → html; the block above the tabs
//   view       (tabId, model) → html; the body of one tab
//   rows       (model) → [{ticket, label, step, done, current, state, shared}]; what the host compares with Linear
// Everything is pure: no fetch, storage, timers or DOM. A throw anywhere counts as a module failure.

// The in-page board modules of this publish, loaded on demand. A new one also needs its line in publish.json.
export const MODULES = {
  // "my-project": () => import("./pb-my-project.mjs"),
};

const KEEPING = "Showing the last data loaded.";
// A warn notice: the title, the reason (errText for a coded error), and an Allow button for a connector denial.
// kept: older content still shows, which the reason then says once.
function errorNotice(title, server, error, hint, kept = false) {
  let reason = error.code ? errText(server, error, hint) : error.message;
  if (kept && !reason.endsWith(KEEPING)) reason = `${reason.replace(/\.$/, "")}. ${KEEPING}`;
  const allow = DENIALS.has(error.code) ? html`<button data-approve="${server}">Allow ${server}</button>` : "";
  return html`<div class="notice" style="--c:var(--warn)"><span>${title}</span><span class="detail">${reason}</span>${allow}</div>`;
}

// The text of ./boards.json beside the page (fetched uncached), or null when there is none.
export function localRegistry(fetchFn) {
  return async () => {
    try {
      const r = await fetchFn("./boards.json", {cache: "no-store"});
      if (!r.ok || !/json/i.test(r.headers.get("content-type") || "")) return null;
      return await r.text();
    } catch { return null; }
  };
}

// The registry's state ({boards, error, source}), start() and apply(ev), the watch handler (the page also feeds it a re-read). A page file wins and the vault is then not watched;
// otherwise watch(handler) feeds mcp events. A bad answer keeps the last good boards and sets `error`; a missing
// file empties them quietly; a refused connector empties them and sets a coded `error`.
export function createRegistry({local, watch, onChange}) {
  const state = {boards: new Map(), error: null, source: null};
  const set = (patch) => { Object.assign(state, patch); onChange(); };
  const load = (text, source) => {
    let boards;
    try { boards = parseBoards(text); } catch (e) { return set({error: {message: e.message}, source}); }
    set({boards, error: null, source});
  };
  const onEvent = (ev) => {
    if (ev.type === "error") {
      const error = ev.error;
      if (isNotFound(error)) return set({boards: new Map(), error: null, source: "vault"});
      const e = {code: error?.code, message: error?.message};
      return set(DENIALS.has(error?.code) ? {boards: new Map(), error: e, source: "vault"} : {error: e, source: "vault"});
    }
    const text = fileText(ev.result);
    if (text == null) return set({error: {code: "tool_error", message: "boards.json: GitHub answered without the file text"}, source: "vault"});
    load(text, "vault");
  };
  async function start() {
    const text = await local();
    if (text != null) return load(text, "page");
    watch(onEvent);
  }
  return {state, start, apply: onEvent};
}

// "Open <label>" button-link for a `link` entry; "" for any other kind or no entry.
export function boardLink(entry) {
  if (!entry || entry.kind !== "link") return "";
  return html`<a class="btn" href="${entry.url}" target="_blank" rel="noopener">Open ${entry.label}</a>`;
}

// Warn notice for a registry error, with an Allow button when a connector denial is the reason; "" for no error.
export const registryNotice = (error, server) =>
  error ? errorNotice(html`The project boards list couldn't be read.`, server, error, KEEPING) : "";

// ---------- board data and Linear answers ----------
/** A board's data file → the module's data. Top-level `"sensitive": true` is refused before the module sees it;
 *  text that isn't JSON goes to parse, which reports it. A parse that returns nothing is an error. */
export function readData(text, mod, now) {
  let doc = null;
  try { doc = JSON.parse(text); } catch { /* parse reports it */ }
  if (doc?.sensitive === true) throw Object.assign(new Error("the data file is marked sensitive"), {code: "sensitive"});
  const data = mod.parse(text, now);
  if (data == null) throw new Error("parse returned no data");
  return data;
}

// What a connector answered: the object carrying `key`, else whatever came instead, so the error can quote it.
const answerOf = (result, key) => parseKey(result, key) ?? payloadOf(result) ?? result?.content;

/** A list_issues answer as issues. Throws when it isn't one, so a wrong shape never reads as "no mismatch". */
export function issuesOf(answer) {
  if (!answer || !Array.isArray(answer.issues) || !answer.issues.length)
    throw new Error(`Linear answered without issues: ${String(JSON.stringify(answer)).slice(0, 160)}`);
  if (answer.hasNextPage) throw new Error("Linear has more than one page of issues for this project");
  return answer.issues;
}

// The ticket fields the host uses, or an error: a ticket without a status would be judged as agreeing.
function toTicket(t, what) {
  const isText = (v) => typeof v === "string";
  if (![t?.id, t?.status, t?.statusType].every(isText) || !(t.dueDate == null || isText(t.dueDate)))
    throw new Error(`Linear answered with an unexpected ${what}: ${String(JSON.stringify(t)).slice(0, 160)}`);
  return {id: t.id, title: t.title, status: t.status, statusType: t.statusType, dueDate: t.dueDate};
}

const closedInLinear = (t) => t.statusType === "completed" || t.statusType === "canceled";
const WAITING_WORDS = {move: "your move", blocked: "blocked"};

/** Where a board and Linear disagree: [{ticket, kind, text, labels}]. A flag for Alex or Bob; it never changes a step.
 *  rows: the module's rows; issues: Map of id → {status, statusType, dueDate}. A ticket not in the map is not judged. */
export function drift(rows, issues, today) {
  const byTicket = new Map();
  for (const r of rows) byTicket.set(r.ticket, [...(byTicket.get(r.ticket) ?? []), r]);
  const out = [];
  for (const [ticket, list] of byTicket) {
    const t = issues.get(ticket);
    if (!t) continue;
    const open = list.filter((r) => !r.done);
    const labels = [...new Set((open.length ? open : list).map((r) => r.label))];
    const add = (kind, text) => out.push({ticket, kind, text, labels});
    if (closedInLinear(t)) { if (open.length) add("closed", `${t.status} in Linear, still open here: ${open[0].step}`); continue; }
    // A shared row's ticket also covers work this board doesn't hold, so it may well stay open.
    if (!open.length) { if (list.every((r) => !r.shared)) add("open", `Done here, still ${t.status} in Linear`); continue; }
    const current = open.filter((r) => r.current);
    if (t.status === "Waiting" && current.length && current.every((r) => Object.hasOwn(WAITING_WORDS, r.state)))
      add("waiting", `Waiting in Linear, ${WAITING_WORDS[current[0].state]} here: ${current[0].step}`);
    if (t.dueDate && t.dueDate < today) add("overdue", `Due ${t.dueDate} in Linear, still open`);
  }
  return out;
}

/** The disagreement card; "" for none. The host shows why when there were no tickets to judge. */
export function driftCard(list) {
  if (!list.length) return "";
  const row = (d) => html`<div class="row"><span class="title"><b>${d.labels.join(", ")}</b> <span class="label">${d.text}</span></span><a class="id" data-ticket="${d.ticket}" href="https://linear.app/alexmoreau/issue/${d.ticket}" target="_blank" rel="noopener">${d.ticket}</a></div>`;
  return html`<section class="sec"><h2>Board and Linear disagree <small>${list.length}</small></h2><div class="list">${list.map(row)}</div></section>`;
}

/** A module's css, limited to its own roots. */
export const scopedCss = (mod) => `@scope (.pb-${mod.id}) {${mod.css}}`;

// ---------- host ----------
const SKELETON = html`<div class="skel" aria-busy="true"><i></i><i></i><i></i></div>`;
const FUNCTIONS = ["parse", "ticketIds", "build", "headline", "summary", "view", "rows"];
const isTab = (t) => Array.isArray(t) && t.length === 2 && t.every((v) => typeof v === "string");
const message = (e) => (e instanceof Error ? e.message : String(e?.message ?? e));
const ticketOf = (key) => key.slice("ticket ".length);   // a ticket watch's id
const entryKey = (e) => JSON.stringify([e?.project, e?.module, e?.data]);
const connectorError = (ev) => ({code: ev.error?.code || "error", message: ev.error?.message || "no reason given"});

/**
 * Loads, watches and paints one in-page board at a time.
 * el: the slot; modules: name → import(); vaultFile(path) → Promise<text>, for headline only; now() → ms
 * watch(kind, input, handler) → unsubscribe. Kinds: "file" {path}, "issues" {project}, "ticket" {id}. The handler gets
 *   mcp events ({type: "data", result} or {type: "error", error}).
 * onChange(): after a paint or an error change, always in a later microtask, so it may call open() again.
 * open(entry): the same entry only re-checks (a new day repaints). close(): drops the board; whatever answers later
 *   paints nothing. error(entry) → null | {kind: "module"|"data"|"linear", code?, message}.
 * headline(entry) → Promise<string|null>, never rejects and never touches the open board or its errors.
 */
export function createHost({el, modules, watch, vaultFile, onChange, now}) {
  // The open board: {entry, key, mod, tab, text, data, held, dataError, list, extra, linearErrors, subs, failed, painted}.
  // Each open makes a new object, so an answer is current only while its board is still `board`.
  let board = null;
  let notifying = false;
  const lastTab = new Map();    // entryKey → the inner tab last chosen, for the life of the page
  const failures = new Map();   // entryKey → module error, kept after close() until that entry opens again
  const today = () => ymd(now());

  function notify() {
    if (notifying) return;
    notifying = true;
    Promise.resolve().then(() => { notifying = false; onChange(); }).catch((e) => console.error("project board redraw failed", e));
  }

  async function load(name) {
    if (!Object.hasOwn(modules, name)) throw new Error(`${name} is not in this publish`);
    const mod = (await modules[name]()).default;
    const missing = !mod ? ["default export"] : [
      ...["id", "css"].filter((k) => typeof mod[k] !== "string"), ...FUNCTIONS.filter((k) => typeof mod[k] !== "function"),
      ...(Array.isArray(mod.tabs) && mod.tabs.length && mod.tabs.every(isTab) ? [] : ["tabs"])];
    if (missing.length) throw new Error(`no usable ${missing.join(", ")}`);
    return mod;
  }

  // ---------- watches ----------
  // A handler counts only while its own subscription is in place: not after close(), a stop, or a second open.
  function subscribe(b, key, kind, input, onEvent) {
    const sub = {off: null};
    b.subs.set(key, sub);
    const current = () => b.subs.get(key) === sub;
    const handler = (ev) => { if (current()) onEvent(b, ev); };
    let off = null;
    try { off = watch(kind, input, handler); } catch (error) { handler({type: "error", error}); }
    if (current()) sub.off = off; else off?.();   // the handler ran inside watch() and stopped this watch
  }
  function unsubscribe(b, key) {
    const sub = b.subs.get(key);
    b.subs.delete(key);
    sub?.off?.();
  }
  const stop = (b) => { for (const key of [...b.subs.keys()]) unsubscribe(b, key); };

  // One get_issue watch per ticket the data names and the project's list doesn't hold.
  function syncTickets(b) {
    if (!b.data || !b.list) return;
    let wanted;
    try { wanted = new Set(b.mod.ticketIds(b.data).filter((id) => !b.list.has(id))); } catch (e) { return fail(b, e); }
    for (const key of [...b.subs.keys()]) if (key.startsWith("ticket ") && !wanted.has(ticketOf(key))) {
      unsubscribe(b, key); b.linearErrors.delete(key); b.extra.delete(ticketOf(key));
    }
    for (const id of wanted) if (!b.failed && !b.subs.has(`ticket ${id}`)) subscribe(b, `ticket ${id}`, "ticket", {id}, (x, ev) => onTicket(x, id, ev));
  }

  // ---------- answers ----------
  function onFile(b, ev) {
    if (ev.type === "error") {
      b.dataError = connectorError(ev);
      if (DENIALS.has(b.dataError.code)) b.text = b.data = b.held = null;
      return refresh(b);
    }
    const text = fileText(ev.result);
    b.dataError = text == null ? {message: `${b.entry.data}: GitHub answered without the file text`} : null;
    if (text != null) { if (b.mod) take(b, text); else b.held = text; }
    refresh(b);
  }
  // A file's text: good data replaces the last, bad data keeps it and sets the error; sensitive data drops it.
  function take(b, text) {
    if (text === b.text) return;
    try { b.data = readData(text, b.mod, now()); b.text = text; } catch (e) {
      const sensitive = e?.code === "sensitive";
      b.dataError = {...(sensitive ? {code: e.code} : {}), message: `${b.entry.module}: ${message(e)}`};
      if (sensitive) b.text = b.data = null;
      return;
    }
    syncTickets(b);
  }
  function onIssues(b, ev) {
    const error = ev.type === "error" ? connectorError(ev) : null;
    if (error) {
      b.linearErrors.set("issues", error);
      if (DENIALS.has(error.code)) b.list = null;
    } else try {
      b.list = new Map(issuesOf(answerOf(ev.result, "issues")).map((t) => toTicket(t, "issue")).map((t) => [t.id, t]));
      b.linearErrors.delete("issues");
    } catch (e) { b.list = null; b.linearErrors.set("issues", {message: message(e)}); }
    syncTickets(b);
    refresh(b);
  }
  function onTicket(b, id, ev) {
    const key = `ticket ${id}`, error = ev.type === "error" ? connectorError(ev) : null;
    if (error) {
      b.linearErrors.set(key, error);
      if (DENIALS.has(error.code)) b.extra.delete(id);
    } else try {
      b.extra.set(id, {...toTicket(answerOf(ev.result, "statusType"), `answer for ${id}`), id});
      b.linearErrors.delete(key);
    } catch (e) { b.extra.delete(id); b.linearErrors.set(key, {message: message(e)}); }
    refresh(b);
  }
  function onModule(b, mod) {
    b.mod = mod;
    const last = lastTab.get(b.key);
    b.tab = mod.tabs.some(([t]) => t === last) ? last : mod.tabs[0][0];
    if (b.held != null) { take(b, b.held); b.held = null; }
    refresh(b);
  }
  // The module can't be used: its error stays until the entry opens again, and its watches stop.
  function fail(b, e, text = `${b.entry.module}: ${message(e)}`) {
    if (board !== b) return;
    const error = {kind: "module", message: text};
    b.failed = true;
    failures.set(b.key, error);
    stop(b);
    el.innerHTML = errorNotice("This project's board couldn't be shown.", "", error);
    notify();
  }

  // ---------- painting ----------
  // Tickets to label and judge, by id; null when Linear gave no usable list, or refuses any of its watches.
  function ticketsOf(b) {
    if (!b.list || [...b.linearErrors.values()].some((e) => DENIALS.has(e.code))) return null;
    return new Map([...b.extra, ...b.list]);
  }
  function noticesOf(b, tickets) {
    const out = [];
    const add = (title, server, e, kept) => out.push(errorNotice(title, server, e, kept ? KEEPING : "Trying again within 5 minutes.", kept));
    if (b.dataError) add("The board's data couldn't be read.", "github", b.dataError, !!b.data);
    const title = tickets ? "Some ticket statuses may be missing or out of date." : "Ticket statuses and the check against Linear are missing.";
    for (const [key, e] of b.linearErrors) add(title, "Linear", e, !!tickets && (key === "issues" || b.extra.has(ticketOf(key))));
    return [...new Set(out.map(String))];   // one refusal on several watches reads once
  }
  // True while the list, or a ticket watch, has neither answered nor failed: no card yet isn't "no disagreement".
  function isChecking(b) {
    if (!b.data) return false;
    const pending = (key) => !b.linearErrors.has(key) && !(key === "issues" ? b.list : b.extra.has(ticketOf(key)));
    return [...b.subs.keys()].some((key) => key !== "file" && pending(key));
  }
  function markup(b, tickets, notices, checking, day) {
    const head = raw(notices.join(""));
    if (!b.data) return html`${head}${b.dataError ? "" : SKELETON}`;
    const {mod} = b, model = mod.build({data: b.data, today: day}), root = (body) => html`<div class="pb-${mod.id}">${body}</div>`;
    const rows = mod.rows(model);
    mod.headline(model);   // the Projects row hides a headline that throws, so it shows here
    const nav = html`<nav class="tabs">${mod.tabs.map(([id, label]) => html`<button type="button" data-pbtab="${id}" aria-current="${id === b.tab ? "page" : "false"}">${label}</button>`)}</nav>`;
    return html`${head}${root(mod.summary(model))}${tickets ? driftCard(drift(rows, tickets, day)) : ""}${checking ? html`<p class="label">Checking Linear…</p>` : ""}${nav}${root(mod.view(b.tab, model))}<style>${raw(scopedCss(mod))}</style>`;
  }
  // Repaints only when the data, the tickets, an error, the tab or the day changed, so a poll never closes an open row.
  function refresh(b) {
    if (b.failed) return;
    const day = today(), tickets = ticketsOf(b), notices = noticesOf(b, tickets), checking = isChecking(b);
    const sorted = tickets && [...tickets.values()].sort((x, y) => (x.id < y.id ? -1 : 1));
    const key = JSON.stringify([b.text, sorted, notices, checking, b.data && b.tab, day]);
    if (key === b.painted) return;
    let out;
    try { out = markup(b, tickets, notices, checking, day); } catch (e) { return fail(b, e); }
    b.painted = key;
    el.innerHTML = out;
    for (const a of tickets ? el.querySelectorAll("[data-ticket]") : []) {
      const t = tickets.get(a.dataset.ticket);
      if (!t) continue;
      a.textContent = `${t.id} · ${t.status}`;
      a.title = `${t.title || ""}${t.dueDate ? ` (due ${fmtDateY(t.dueDate, null)})` : ""}`;
    }
    notify();
  }

  // ---------- API ----------
  function close() {
    if (!board) return;
    const b = board;
    board = null;
    el.innerHTML = "";
    stop(b);
  }
  function open(entry) {
    const key = entryKey(entry);
    if (board?.key === key) return refresh(board);
    close();
    failures.delete(key);
    const b = board = {entry, key, mod: null, tab: null, text: null, data: null, held: null, dataError: null,
      list: null, extra: new Map(), linearErrors: new Map(), subs: new Map(), failed: false, painted: null};
    if (!Object.hasOwn(modules, entry.module)) return fail(b, null, `${entry.module} is not in this publish`);
    refresh(b);
    subscribe(b, "file", "file", {path: entry.data}, onFile);
    subscribe(b, "issues", "issues", {project: entry.project}, onIssues);
    load(entry.module).then((mod) => { if (board === b) onModule(b, mod); }).catch((e) => fail(b, e));
  }
  function setTab(id) {
    if (!board?.mod || !board.mod.tabs.some(([t]) => t === id)) return;
    board.tab = id;
    lastTab.set(board.key, id);
    refresh(board);
  }
  function error(entry) {
    const key = entryKey(entry);
    if (failures.has(key)) return failures.get(key);
    if (board?.key !== key) return null;
    if (board.dataError) return {kind: "data", ...board.dataError};
    const all = [...board.linearErrors.values()], linear = all.find((e) => DENIALS.has(e.code)) ?? all[0];
    return linear ? {kind: "linear", ...linear} : null;
  }
  async function headline(entry) {
    try {
      const mod = await load(entry.module);
      const line = mod.headline(mod.build({data: readData(await vaultFile(entry.data), mod, now()), today: today()}));
      return typeof line === "string" && line.trim() ? line : null;
    } catch { return null; }
  }
  return {open, close, setTab, headline, error};
}
