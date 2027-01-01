import test from "node:test";
import assert from "node:assert/strict";
import { parseHash, formatHash, tabsHtml, selectHtml, createTabs } from "./frame.mjs";

const IDS = ["dashboard", "projects", "goals"], SUBS = { project: "projects" };
const TABS = [["dashboard", "Dashboard"], ["projects", "Projects"], ["goals", "<Goals>"]];

test("parseHash: tabs, sub-routes, unknown", () => {
  assert.deepEqual(parseHash("#goals", IDS), { tab: "goals", sub: null });
  assert.deepEqual(parseHash("projects", IDS), { tab: "projects", sub: null });
  assert.deepEqual(parseHash("#project.abc-1", IDS, SUBS), { tab: "projects", sub: "abc-1" });
  assert.equal(parseHash("#project.", IDS, SUBS), null);
  assert.equal(parseHash("#project.x", IDS), null);
  assert.equal(parseHash("#nope", IDS, SUBS), null);
  assert.equal(parseHash("", IDS), null);
  assert.equal(parseHash("#toString.x", IDS, SUBS), null);
});

test("formatHash round-trips parseHash", () => {
  assert.equal(formatHash({ tab: "goals", sub: null }, SUBS), "#goals");
  assert.equal(formatHash({ tab: "projects", sub: "abc-1" }, SUBS), "#project.abc-1");
  assert.equal(formatHash({ tab: "goals", sub: "x" }, SUBS), "#goals");
  for (const h of ["#dashboard", "#project.p9"]) assert.equal(formatHash(parseHash(h, IDS, SUBS), SUBS), h);
});

test("tabsHtml: aria-current on the current tab, none on a sub-route, labels escaped or custom", () => {
  const out = tabsHtml(TABS, { tab: "goals", sub: null });
  assert.match(out, /data-tab="goals" aria-current="page">&lt;Goals&gt;</);
  assert.equal((out.match(/aria-current="page"/g) || []).length, 1);
  assert.doesNotMatch(tabsHtml(TABS, { tab: "projects", sub: "x" }), /aria-current="page"/);
  assert.match(tabsHtml(TABS, { tab: "dashboard", sub: null }, id => `${id} <small>3</small>`), /projects <small>3<\/small>/);
});

test("selectHtml: one selected option", () => {
  const out = selectHtml(TABS, { tab: "projects", sub: "x" });
  assert.match(out, /<option value="projects" selected>Projects<\/option>/);
  assert.equal((out.match(/selected/g) || []).length, 1);
});

// createTabs against a minimal DOM: enough to show it renders, switches sections and leaves the hash alone.
function fakePage(hash) {
  const on = {}, replaced = [];
  globalThis.addEventListener = (n, f) => { (on[n] ??= []).push(f); };
  globalThis.document = { addEventListener: (n, f) => { (on["doc:" + n] ??= []).push(f); } };
  globalThis.location = { hash };
  globalThis.history = { replaceState: (a, b, h) => replaced.push(h) };
  return { on, replaced, click: (tab) => on["doc:click"].forEach((f) => f({ preventDefault() {}, target: { closest: () => ({ dataset: { tab } }) } })) };
}
test("createTabs hash: false renders and switches without reading or writing the hash", () => {
  const pg = fakePage("#trip/b"), nav = {}, sections = { a: {}, b: {} }, shown = [];
  const t = createTabs({ tabs: [["a", "A"], ["b", "B"]], nav, hash: false, section: (id) => sections[id], onShow: (s) => shown.push(s.tab) });
  t.start();
  assert.equal(t.state.tab, "a");
  pg.click("b");
  assert.deepEqual([shown, sections.a.hidden, sections.b.hidden], [["a", "b"], true, false]);
  assert.match(nav.innerHTML, /data-tab="b" aria-current="page"/);
  assert.deepEqual(pg.replaced, []);
  assert.equal(pg.on.hashchange, undefined);
});
test("createTabs default keeps routing on the hash", () => {
  const pg = fakePage("#b"), t = createTabs({ tabs: [["a", "A"], ["b", "B"]], nav: {} });
  t.start();
  assert.equal(t.state.tab, "b");
  pg.click("a");
  assert.deepEqual(pg.replaced, ["#a"]);
  assert.equal(pg.on.hashchange.length, 1);
});
