import test from "node:test";
import assert from "node:assert/strict";
import { fileText, isSensitive, stripFrontmatter, frontmatterDate, renderMarkdown, inlineMarkdown, wikiTarget, listingNames, createVault } from "./vault.mjs";

test("fileText reads each shape GitHub answers with", () => {
  assert.equal(fileText({ content: [{ type: "text", text: "successfully downloaded text file" }, { type: "resource", resource: { text: "# Hi" } }] }), "# Hi");
  const content = Buffer.from("# Café").toString("base64");
  assert.equal(fileText({ content, encoding: "base64" }), "# Café");
  assert.equal(fileText({ payload: { content, encoding: "base64" }, content: [] }), "# Café");
  assert.equal(fileText("# Hi"), "# Hi");
  assert.equal(fileText(null), null);
});

test("frontmatter: sensitive, dates, and the text without it", () => {
  assert.equal(isSensitive("---\ntitle: x\nsensitive: true\n---\nbody"), true);
  assert.equal(isSensitive("---\ntitle: x\n---\nsensitive: true"), false);
  assert.equal(stripFrontmatter("---\na: 1\n---\nbody"), "body");
  assert.equal(frontmatterDate("---\nas_of: 2027-01-04\nupdated: 2027-01-02\n---\n"), "2027-01-04");
  assert.equal(frontmatterDate("---\nupdated: '2027-01-02'\n---\n"), "2027-01-02");
  assert.equal(frontmatterDate("---\ntitle: x\n---\nas_of: 2027-01-04"), null);
});

test("renderMarkdown: headings, nested lists, tables, links", () => {
  const out = renderMarkdown("---\na: 1\n---\n### Head\n- one *it* **b** `c`\n  - nested\n\n| Goal | Status |\n|---|---|\n| ~~Ski~~ | no |\n\n[[tasks/PS-12|the task]] [site](https://example.com) [other note](../x.md)");
  assert.doesNotMatch(out, /a: 1/);
  assert.match(out, /<h4>Head<\/h4><ul><li>one <i>it<\/i> <b>b<\/b> <code>c<\/code><ul><li>nested<\/li><\/ul><\/li><\/ul>/);
  assert.match(out, /<th>Goal<\/th><th>Status<\/th>.*<td><s>Ski<\/s><\/td>/);
  assert.match(out, /data-vault="tasks\/PS-12.md">the task<\/a>/);
  assert.match(out, /<a href="https:\/\/example.com" target="_blank" rel="noopener">site<\/a> other note/);
});

test("renderMarkdown never lets a note's own markup through", () => {
  const out = renderMarkdown('[<img src=x onerror=1>](https://a.b/"x) `<b>` [[tasks/a"b|<i>]] <script>x</script> a_b_c');
  assert.doesNotMatch(out, /<img|<b>|<i>|<script|"x/);
  assert.match(out, /a_b_c/);
  assert.doesNotMatch(renderMarkdown("a \u00000\u0000 b"), /undefined|\u0000/);
});

test("inlineMarkdown strikes through", () => assert.equal(inlineMarkdown("~~Skiing~~ **Running**"), "<s>Skiing</s> <b>Running</b>"));

test("wikiTarget opens notes, and nothing outside the vault or in the journal", () => {
  assert.equal(wikiTarget("tasks/PS-12"), "tasks/PS-12.md");
  assert.equal(wikiTarget("projects/trip-app/overview.md|the app"), "projects/trip-app/overview.md");
  for (const bad of ["PS-12", "tasks/../x", "/etc/x", "tasks//x", "tasks\\x", "tasks/%2e%2e/x", "a/x.pdf", "notes/journal/2027-01-04", "Notes/Journal/2027-01-04"])
    assert.equal(wikiTarget(bad), null, bad);
});

test("listingNames: files or folders, from each shape", () => {
  const list = [{ name: "2027.md", type: "file" }, { name: "old", type: "dir" }];
  for (const raw of [list, { payload: list }, { content: [{ type: "text", text: JSON.stringify(list) }] }]) {
    assert.deepEqual(listingNames(raw), ["2027.md"]);
    assert.deepEqual(listingNames(raw, "dir"), ["old"]);
  }
});

test("createVault.file: caches, refuses a sensitive file and a path that isn't allowed", async () => {
  const asked = [];
  const call = async (server, tool, { path }) => { asked.push(path); return path === "x/secret.md" ? "---\nsensitive: true\n---\nno" : "# Hi"; };
  const vault = createVault({ call, allow: (path) => path.startsWith("x/") });
  assert.equal(await vault.file("x/a.md"), "# Hi");
  await vault.file("x/a.md");
  assert.deepEqual(asked, ["x/a.md"]);
  await vault.file("x/a.md", { refresh: true });
  await assert.rejects(vault.file("x/secret.md"), (e) => e.code === "sensitive");
  await assert.rejects(vault.file("y/a.md"), (e) => e.code === "not_allowed");
  assert.deepEqual(asked, ["x/a.md", "x/a.md", "x/secret.md"]);
});

test("createVault.list: an empty folder is empty, an answer that isn't a listing is an error", async () => {
  const list = (answer, options) => createVault({ call: async () => answer, ...options }).list("d/");
  assert.deepEqual(await list({ payload: [{ name: "a.md", type: "file" }] }), ["a.md"]);
  assert.deepEqual(await list({ content: [{ type: "text", text: "[]" }] }), []);
  await assert.rejects(list({ content: [{ type: "text", text: "rate limited" }] }), (e) => e.code === "tool_error");
  await assert.rejects(list([], { allow: () => false }), (e) => e.code === "not_allowed");
  assert.deepEqual(await list([{ name: "a.md" }], { allow: () => false, allowList: () => true }), ["a.md"]);
});
