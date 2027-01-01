import test from "node:test";
import assert from "node:assert/strict";
import { sectionError, errText, retryDelay, canStartCall, isNotFound, parseKey, payloadOf, retryIn, createConnectors } from "./connectors.mjs";

test("sectionError: reauth mentions Reconnect and offers Allow", () => {
  const h = sectionError("Linear", { code: "needs_reauth" });
  assert.match(h, /Reconnect Linear/);
  assert.match(h, /data-approve="Linear"/);
});

test("sectionError: tool_error message is escaped, no Allow button", () => {
  const h = sectionError("github", { code: "tool_error", message: "<script>alert(1)</script>" });
  assert.doesNotMatch(h, /<script>/);
  assert.match(h, /&lt;script&gt;/);
  assert.doesNotMatch(h, /data-approve/);
});

test("sectionError: denial codes offer Allow; unknown code falls back", () => {
  for (const code of ["server_not_connected", "selection_required", "not_in_manifest", "blocked_by_policy", "approval_required", "not_granted", "capability_disabled", "consent_required"])
    assert.match(sectionError("X", { code }), /data-approve="X"/);
  assert.match(sectionError("X", { code: "weird" }), /couldn&#39;t be reached \(weird\)/);
  assert.match(sectionError("X", { code: "weird" }), /Try Reload/);
});

test("sectionError: local codes not_allowed and sensitive say why, with no Allow and no Reload", () => {
  const na = sectionError("github", { code: "not_allowed", message: "path outside the allowlist" });
  assert.match(na, /outside the board&#39;s allowlist/);
  const se = sectionError("github", { code: "sensitive" });
  assert.match(se, /marked sensitive, so the board doesn&#39;t show it/);
  for (const h of [na, se]) {
    assert.doesNotMatch(h, /data-approve/);
    assert.doesNotMatch(h, /Reload/);
  }
});

test("sectionError: no code means a render failure, not a connector failure", () => {
  for (const e of [undefined, new TypeError("x is undefined")]) {
    const h = sectionError("Linear", e);
    assert.match(h, /This section failed to render/);
    assert.doesNotMatch(h, /Linear|data-approve/);
  }
});

test("retryDelay retries only retryable errors", () => {
  assert.equal(retryDelay({ code: "upstream_error" }), null);
  assert.equal(retryDelay({ code: "upstream_error", retryable: false, retryAfterMs: 50 }), null);
  assert.equal(retryDelay({ code: "needs_reauth", retryable: "true" }), null);
  assert.equal(retryDelay(null), null);
  assert.equal(retryDelay(undefined), null);
});

test("retryDelay honors retryAfterMs, clamped to 60 s", () => {
  assert.equal(retryDelay({ code: "upstream_error", retryable: true, retryAfterMs: 50 }), 50);
  assert.equal(retryDelay({ code: "upstream_error", retryable: true, retryAfterMs: 0 }), 0);
  assert.equal(retryDelay({ code: "server_unavailable", retryable: true, retryAfterMs: 120000 }), 60000);
});

test("retryDelay falls back to 500–1500 ms random", () => {
  assert.equal(retryDelay({ code: "server_unavailable", retryable: true }, () => 0), 500);
  assert.equal(retryDelay({ code: "server_unavailable", retryable: true }, () => 0.999), 1499);
  assert.equal(retryDelay({ code: "server_unavailable", retryable: true, retryAfterMs: NaN }, () => 0.5), 1000);
  assert.equal(retryDelay({ code: "server_unavailable", retryable: true, retryAfterMs: -5 }, () => 0.5), 1000);
});

test("canStartCall: a server that has answered never waits; others wait while any first call is in flight", () => {
  assert.equal(canStartCall("bq", new Set(), new Map()), true);
  assert.equal(canStartCall("bq", new Set(), new Map([["gh", 1]])), false);
  assert.equal(canStartCall("bq", new Set(), new Map([["bq", 1]])), false);
  assert.equal(canStartCall("bq", new Set(["bq"]), new Map([["gh", 1]])), true);
  assert.equal(canStartCall("bq", new Set(["bq", "gh"]), new Map()), true);
});

test("canStartCall: a waiter past the max wait goes ahead", () => {
  assert.equal(canStartCall("bq", new Set(), new Map([["gh", 1]]), 14999, 15000), false);
  assert.equal(canStartCall("bq", new Set(), new Map([["gh", 1]]), 15000, 15000), true);
});

test("isNotFound", () => {
  assert.equal(isNotFound({ code: "not_found" }), true);
  assert.equal(isNotFound({ code: "tool_error", message: "Not Found" }), true);
  assert.equal(isNotFound({ code: "tool_error", message: "failed to get file contents: 404 Not Found" }), true);
  assert.equal(isNotFound({ code: "tool_error", message: "no file at that path" }), false);
  assert.equal(isNotFound({ code: "needs_reauth" }), false);
  assert.equal(isNotFound({ code: "sensitive", message: "sensitive file" }), false);
  assert.equal(isNotFound(null), false);
});

test("errText: hint closes the generic fallback; consent_required has its own copy", () => {
  assert.equal(errText("Linear", { code: "upstream_error" }), "Linear couldn't be reached (upstream_error). Try Reload.");
  assert.equal(errText("Linear", { code: "upstream_error" }, "Showing the last data loaded."), "Linear couldn't be reached (upstream_error). Showing the last data loaded.");
  assert.match(errText("github", { code: "consent_required" }), /needs your OK/);
});

test("parseKey reads the payload, a JSON string payload, or JSON text blocks", () => {
  assert.deepEqual(parseKey({ payload: { issues: [1] } }, "issues"), { issues: [1] });
  assert.deepEqual(parseKey({ payload: '{"issues":[2]}' }, "issues"), { issues: [2] });
  assert.deepEqual(parseKey({ content: [{ type: "text", text: '{"projects":' }, { type: "text", text: "[]}" }] }, "projects"), { projects: [] });
  assert.equal(parseKey({ content: [{ type: "text", text: "nope" }] }, "projects"), null);
  assert.equal(payloadOf(null), null);
});

test("retryIn reads retryAfterMs or the message", () => {
  assert.equal(retryIn({ retryAfterMs: 2500 }), 3);
  assert.equal(retryIn({ message: "API rate limit, retry after 40s" }), 40);
  assert.equal(retryIn({}), 0);
});

const fakeMcp = (script) => {
  const calls = [];
  return { calls, callTool: async (server, tool, input, opts) => { calls.push({ server, tool, opts }); return script(calls.length, server, tool); } };
};

test("createConnectors.call: retries a retryable rejection once with refresh, then tags the server", async () => {
  const mcp = fakeMcp((n) => { if (n === 1) throw { code: "server_unavailable", retryable: true, retryAfterMs: 0 }; return { payload: { ok: 1 } }; });
  const { call, ok } = createConnectors({ mcp });
  assert.deepEqual(await call("Linear", "list_issues", {}), { payload: { ok: 1 } });
  assert.equal(mcp.calls.length, 2);
  assert.equal(mcp.calls[1].opts.cache.refresh, true);
  assert.ok(ok.has("Linear"));
  const bad = createConnectors({ mcp: fakeMcp(() => { throw { code: "needs_reauth", message: "x" }; }) });
  await assert.rejects(bad.call("github", "get_me", {}), (e) => e.code === "needs_reauth" && e.server === "github");
});

test("createConnectors.call: a non-retryable rejection is not retried; cache null sends no cache", async () => {
  const mcp = fakeMcp(() => { throw { code: "tool_error", message: "404 Not Found" }; });
  const { call } = createConnectors({ mcp, cache: null });
  await assert.rejects(call("github", "get_file_contents", {}), (e) => isNotFound(e));
  assert.equal(mcp.calls.length, 1);
  assert.equal(mcp.calls[0].opts, undefined);
  await assert.rejects(createConnectors({ mcp: null }).call("x", "y", {}), (e) => e.code === "server_not_connected");
});

test("createConnectors.call: a second server's first call waits for the first server's first call", async () => {
  let release;
  const order = [];
  const mcp = { callTool: (server) => { order.push("start " + server); return server === "A" ? new Promise((r) => { release = () => r("a"); }) : Promise.resolve("b"); } };
  const { call } = createConnectors({ mcp });
  const a = call("A", "t", {}), b = call("B", "t", {});
  await new Promise((r) => setTimeout(r, 20));
  assert.deepEqual(order, ["start A"]);
  release();
  assert.equal(await a, "a"); assert.equal(await b, "b");
  assert.deepEqual(order, ["start A", "start B"]);
});

test("createConnectors.allow asks for that server's consent, then runs the probe", async () => {
  const asked = [];
  const perms = { request: async (names) => { asked.push(names); return {}; }, state: async () => "granted" };
  const { allow } = createConnectors({ mcp: fakeMcp(() => ({})), perms });
  assert.equal(await allow("Linear", async () => "probed"), "probed");
  assert.deepEqual(asked, [["mcp:Linear"]]);
});

const fakePerms = (state, o = {}) => {
  const log = [];
  return { log, state: async (n) => { log.push("state " + n); return state; }, request: async (names) => { log.push("request " + names); return {}; },
    manage: async () => { log.push("manage"); }, ...o };
};
const allowWith = (perms) => createConnectors({ mcp: fakeMcp(() => ({})), perms }).allow("Linear", async () => "probed");
test("allow: an undecided connector gets the dialog, not the panel", async () => {
  const p = fakePerms("prompt");
  assert.equal(await allowWith(p), "probed");
  assert.deepEqual(p.log, ["state mcp:Linear", "request mcp:Linear"]);
});
test("allow: a declined or turned-off connector opens the Permissions panel, since asking again shows no dialog", async () => {
  for (const state of ["denied", "unavailable"]) {
    const p = fakePerms(state);
    assert.equal(await allowWith(p), "probed");
    assert.deepEqual(p.log, ["state mcp:Linear", "manage"], state);
  }
});
test("allow: the probe still runs when the panel won't open, there is no panel, or the state can't be read", async () => {
  assert.equal(await allowWith(fakePerms("denied", { manage: async () => { throw { code: "unavailable" }; } })), "probed");
  const none = fakePerms("denied", { manage: undefined });
  assert.equal(await allowWith(none), "probed");
  assert.deepEqual(none.log, ["state mcp:Linear", "request mcp:Linear"]);
  const blind = fakePerms("", { state: async () => { throw new Error("no"); } });
  assert.equal(await allowWith(blind), "probed");
  assert.deepEqual(blind.log, ["request mcp:Linear"]);
  assert.equal(await allowWith(null), "probed");
});
test("errText: not connected covers a connector that is off for the page", () => {
  const s = errText("Linear", { code: "server_not_connected" });
  assert.match(s, /Permissions menu/);
  assert.match(s, /Settings → Connectors/);
});
test("consent_denied (what claude.ai sends after a decline) is a denial with its own copy and an Allow button", () => {
  assert.match(errText("github", { code: "consent_denied" }), /declined.*Allow.*reload/i);
  assert.match(sectionError("github", { code: "consent_denied" }), /data-approve="github"/);
});
