// Page frame shared by the boards: tabs with hash routing and one side panel with a Back stack.
// Pure helpers (parseHash, formatHash, tabsHtml, selectHtml) are exported for tests; the panel CSS is in theme.css.
import { esc } from "./html.mjs";

// "#overview" -> {tab: "overview", sub: null}; with subs {project: "projects"}, "#project.X" -> {tab: "projects", sub: "X"}.
// null when the hash names no tab.
export function parseHash(hash, ids, subs = {}) {
  const h = String(hash ?? "").replace(/^#/, "");
  const dot = h.indexOf(".");
  if (dot > 0 && Object.hasOwn(subs, h.slice(0, dot)) && h.length > dot + 1) return { tab: subs[h.slice(0, dot)], sub: h.slice(dot + 1) };
  return ids.includes(h) ? { tab: h, sub: null } : null;
}

export function formatHash(state, subs = {}) {
  if (state.sub == null) return "#" + state.tab;
  const prefix = Object.keys(subs).find(k => subs[k] === state.tab);
  return prefix ? `#${prefix}.${state.sub}` : "#" + state.tab;
}

// Tab buttons; a sub-route (a project page) leaves every tab without aria-current="page". label(id) returns markup.
export const tabsHtml = (tabs, state, label = null) => tabs.map(([id, text]) =>
  `<button type="button" data-tab="${esc(id)}" aria-current="${state.tab === id && state.sub == null ? "page" : "false"}">${label ? label(id) : esc(text)}</button>`).join("");

export const selectHtml = (tabs, state) => tabs.map(([id, text]) =>
  `<option value="${esc(id)}"${state.tab === id ? " selected" : ""}>${esc(text)}</option>`).join("");

/**
 * Tabs: renders the nav (and the phone <select>), routes on the hash, handles [data-tab] clicks.
 *   tabs: [[id, label], ...]; nav, select (optional) elements; fallback tab id; subs: {hashPrefix: tabId}
 *   label(id): label markup (counts); section(id): the tab's element, shown only while its tab is current
 *   onShow(state, prev): after every change (the board loads the tab here)
 *   hash: false leaves the hash to the board (one that routes on more than the tab); it calls go() itself
 * Returns {go(tab, sub), render(), state}. Call go() or start() once to show the first tab.
 */
export function createTabs({ tabs, nav, select = null, fallback = tabs[0][0], subs = {}, label = null, section = null, onShow = () => {}, hash = true }) {
  const ids = tabs.map(([id]) => id);
  const t = { state: { tab: fallback, sub: null } };
  t.render = () => {
    nav.innerHTML = tabsHtml(tabs, t.state, label);
    if (select) select.innerHTML = selectHtml(tabs, t.state);
    if (section) for (const id of ids) { const el = section(id); if (el) el.hidden = id !== t.state.tab; }
  };
  t.go = (tab, sub = null) => {
    if (!ids.includes(tab)) { tab = fallback; sub = null; }
    const prev = t.state;
    t.state = { tab, sub };
    const h = formatHash(t.state, subs);
    if (hash && location.hash !== h) try { history.replaceState(null, "", h); } catch { /* sandboxed history */ }
    t.render();
    onShow(t.state, prev);
  };
  t.fromHash = () => hash ? parseHash(location.hash, ids, subs) : null;
  t.start = () => { const h = t.fromHash(); t.go(h ? h.tab : fallback, h ? h.sub : null); };
  if (hash) addEventListener("hashchange", () => {
    const h = t.fromHash();
    if (h && (h.tab !== t.state.tab || h.sub !== t.state.sub)) t.go(h.tab, h.sub);
  });
  select?.addEventListener("change", ev => t.go(ev.target.value));
  document.addEventListener("click", ev => {
    const b = ev.target.closest?.("[data-tab]");
    if (b) { ev.preventDefault(); t.go(b.dataset.tab); }
  });
  return t;
}

/**
 * One side panel: title, Back (from the second view on), Close, Escape. open(view) pushes {title, ...};
 * load(view) resolves to the body markup; a rejection goes through onError(e, view). A result that lands after
 * another open/back/close is dropped.
 */
export function createPanel({ label = "Details", load, onError = () => `<div class="notice" style="--c:var(--bad)">Could not load this.</div>` }) {
  const el = document.createElement("aside");
  el.className = "panel"; el.hidden = true;
  el.setAttribute("role", "dialog"); el.setAttribute("aria-label", label);
  el.innerHTML = `<div class="panel-head"><button class="btn" type="button" data-panel="back" hidden>Back</button><span class="panel-title"></span><button class="btn" type="button" data-panel="close">Close</button></div><div class="panel-body md"></div>`;
  document.body.append(el);
  const backBtn = el.querySelector("[data-panel=back]"), title = el.querySelector(".panel-title"), body = el.querySelector(".panel-body");
  const stack = [];
  async function render() {
    const view = stack.at(-1);
    if (!view) { el.hidden = true; return; }
    el.hidden = false;
    title.textContent = view.title;
    backBtn.hidden = stack.length < 2;
    body.innerHTML = `<div class="skel" aria-busy="true" aria-label="Loading"><i></i><i></i><i></i></div>`;
    let out;
    try { out = await load(view); } catch (e) { console.error(e); out = onError(e, view); }
    if (stack.at(-1) !== view) return;
    body.innerHTML = String(out); body.scrollTop = 0;
  }
  const p = {
    stack,
    open(view) { stack.push(view); render(); },
    back() { stack.pop(); render(); },
    close() { stack.length = 0; render(); },
  };
  el.addEventListener("click", ev => {
    const b = ev.target.closest("[data-panel]");
    if (b) p[b.dataset.panel]();
  });
  document.addEventListener("keydown", ev => { if (ev.key === "Escape" && stack.length) p.close(); });
  return p;
}
