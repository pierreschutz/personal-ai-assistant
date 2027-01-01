import test from "node:test";
import assert from "node:assert/strict";
import { esc, html, raw, Html } from "./html.mjs";

test("esc: the five characters, null and numbers", () => {
  assert.equal(esc(`<a href="x" title='y'>&</a>`), "&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;");
  assert.equal(esc(null), "");
  assert.equal(esc(undefined), "");
  assert.equal(esc(0), "0");
});

test("html: escapes interpolations, keeps the literal markup", () => {
  const name = `<img onerror="x">`;
  assert.equal(String(html`<td class="n">${name}</td>`), `<td class="n">&lt;img onerror=&quot;x&quot;&gt;</td>`);
});

test("html: nested html and raw pass through, once", () => {
  const cell = html`<b>${"a&b"}</b>`;
  assert.equal(String(html`<tr>${cell}${raw("<svg/>")}</tr>`), "<tr><b>a&amp;b</b><svg/></tr>");
  assert.equal(raw(cell), cell);
});

test("html: arrays join with each item escaped; null, undefined, false render nothing; 0 renders", () => {
  const rows = ["<x>", html`<i>y</i>`, null];
  assert.equal(String(html`<ul>${rows}</ul>`), "<ul>&lt;x&gt;<i>y</i></ul>");
  assert.equal(String(html`${undefined}${false}${0}`), "0");
});

test("Html: string form works with +, templates and innerHTML-style assignment", () => {
  const h = html`<p>${"q"}</p>`;
  assert.ok(h instanceof Html);
  assert.equal("" + h, "<p>q</p>");
  assert.equal(`${h}!`, "<p>q</p>!");
});
