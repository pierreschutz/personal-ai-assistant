// Connector calls for Bob's claude.ai artifacts (the `mcp` capability), shared by every board.
// createConnectors() gives one `call` that every connector read goes through: a first-call gate so consent
// prompts from different servers never collide, one unattended retry of a retryable rejection (reads only),
// errors tagged with their server, and a consent watch that reloads the page's data once a parked prompt is
// granted. The pure helpers below (error copy, Allow button, result parsing) are tested in connectors.test.mjs.
// Usage: docs/task-board.md.
import { esc } from "./html.mjs";

// ---------- pure helpers ----------

// Error codes Alex fixes by allowing or reconnecting; they get an Allow button and drop rendered data.
export const DENIALS = new Set(["needs_reauth", "server_not_connected", "selection_required", "not_in_manifest", "blocked_by_policy",
  "approval_required", "not_granted", "capability_disabled", "capability_removed", "consent_required",
  "consent_denied"]);   // not in the published types; seen live after a decline

// The tool result's payload (parsed when it arrives as a JSON string).
export const payloadOf = (r) => { const p = r && r.payload; if (typeof p === "string") { try { return JSON.parse(p); } catch { return p; } } return p; };

// The result object carrying `key`: the payload, else JSON in the text/resource content blocks, else null.
export function parseKey(raw, key) {
  const p = payloadOf(raw);
  if (p && typeof p === "object" && key in p) return p;
  const blocks = raw?.content || [];
  const text = (Array.isArray(blocks) ? blocks : []).map((b) => b?.resource?.text ?? b?.text).filter((t) => typeof t === "string").join("");
  try { const v = JSON.parse(text); return v && typeof v === "object" && key in v ? v : null; } catch { return null; }
}

// Guidance for a failed call, by code. `hint` closes the generic fallback (what the page does next).
export function errText(server, e, hint = "Try Reload.") {
  switch (e?.code) {
    case "needs_reauth": return `Reconnect ${server} in claude.ai Settings → Connectors.`;
    case "server_not_connected": return `${server} is off for this page or not connected. Turn it on from the page's Permissions menu, or add it in claude.ai Settings → Connectors.`;
    case "selection_required": return `Choose which ${server} connector this page uses (claude.ai prompts for it).`;
    case "not_in_manifest": return `${server} is turned off for this page. Turn it on from the page's Permissions menu.`;
    case "blocked_by_policy": return `Your organization blocks this ${server} tool.`;
    case "approval_required": return `${server} needs your approval to load.`;
    case "consent_required": return `${server} needs your OK for this page.`;
    case "consent_denied": return `You declined ${server} for this page. Use Allow or the page's Permissions menu; if this stays, reload the page.`;
    case "not_allowed": return `This section asks for something outside the board's allowlist, so it isn't shown.${e.message ? ` (${e.message})` : ""}`;
    case "sensitive": return "This file is marked sensitive, so the board doesn't show it.";
    case "tool_error": return `${server} returned an error: ${e.message}`;
    default: return `${server} couldn't be reached (${e?.code || "error"}). ${hint}`;
  }
}

// HTML for a failed section: guidance, plus an Allow button (data-approve) for denial codes.
export function sectionError(server, e, hint) {
  // No code means the page's own render bug, not a connector failure.
  if (!e?.code) return `<div class="notice" style="--c:var(--warn)"><span>This section failed to render.</span></div>`;
  const deny = DENIALS.has(e.code);
  const btn = deny ? `<button data-approve="${esc(server)}">Allow</button>` : "";
  return `<div class="notice" style="--c:${deny ? "var(--bad)" : "var(--warn)"}"><span>${esc(errText(server, e, hint))}</span>${btn}</div>`;
}

// A file or object the connector could not find (a 404 from the tool). Denials and "tool/server not found" are not.
export function isNotFound(e) {
  if (!e || DENIALS.has(e.code)) return false;
  if (e.code === "not_found") return true;
  return e.code === "tool_error" && /\b404\b|^\s*not found\b|does not exist|no such file/i.test(String(e.message || ""));
}

export const isRateLimit = (e) => !!e && (e.code === "rate_limited" || /rate limit/i.test(e.message || ""));
// Seconds until a rate-limited call may retry (retryAfterMs, else "retry after Ns" in the message), 0 when unknown.
export const retryIn = (e) => e?.retryAfterMs ? Math.ceil(e.retryAfterMs / 1000) : +((e?.message || "").match(/retry after (\d+)s/)?.[1] || 0);

// Delay before the single unattended retry of a rejection, or null when it must not be retried.
// Only `retryable: true` errors qualify; honor retryAfterMs (the shell clamps it at 60 s), else 500–1500 ms.
export function retryDelay(e, rand = Math.random) {
  if (e?.retryable !== true) return null;
  const ms = e.retryAfterMs;
  return Number.isFinite(ms) && ms >= 0 ? Math.min(ms, 60000) : 500 + Math.floor(rand() * 1000);
}

// First-call gate: a server's first call may hold its consent prompt, and prompts from different servers collide.
// A call may start now if its server has already answered, or no first call is in flight on any server; a waiter
// that has waited maxWaitMs stops waiting (a parked prompt must not freeze every other server).
export function canStartCall(server, ok, inflightFirst, waitedMs = 0, maxWaitMs = Infinity) {
  return ok.has(server) || inflightFirst.size === 0 || waitedMs >= maxWaitMs;
}

// ---------- runtime ----------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
export const DEFAULT_CACHE = { staleTime: 300000, gcTime: 1800000 };

/**
 * mcp: the resolved `claude.use("mcp")` namespace (null/false when unavailable)
 * perms: the resolved `claude.use("permissions")` namespace, or null
 * cache: default callTool cache options (null for none); per call: call(server, tool, input, {refresh, cache})
 * onConsent(servers): called after servers that failed before consent flip to granted (on focus / tab return)
 * gateMaxWaitMs: how long a waiter waits on another server's parked first call (default 15 s)
 */
export function createConnectors({ mcp, perms = null, cache = DEFAULT_CACHE, onConsent = null, gateMaxWaitMs = 15000 } = {}) {
  const ok = new Set(), gate = new Map(), waiting = new Set();
  let rechecking = false;
  const opts = (refresh, c) => {
    const base = c === undefined ? cache : c;
    return base ? { cache: refresh ? { ...base, refresh: true } : base } : refresh ? { cache: { refresh: true } } : undefined;
  };
  const tag = (server, e) => ({ code: e?.code || "error", message: e?.message, retryable: e?.retryable, retryAfterMs: e?.retryAfterMs, result: e?.result, server });

  async function attempt(server, tool, input, refresh, c) {
    try { return await mcp.callTool(server, tool, input, opts(refresh, c)); }
    catch (e) {
      const ms = retryDelay(e);
      if (ms == null) throw e;
      await sleep(ms);
      return await mcp.callTool(server, tool, input, opts(true, c));
    }
  }
  // A server that failed before its consent was granted: watched until it flips, then onConsent reloads.
  function watchConsent(server) {
    if (!perms || waiting.has(server)) return;
    perms.state("mcp:" + server).catch(() => "unavailable").then((st) => { if (st !== "granted") waiting.add(server); });
  }
  async function recheckConsent() {
    if (!perms || !waiting.size || rechecking || globalThis.document?.visibilityState === "hidden") return;
    rechecking = true;   // focus and visibilitychange often fire together
    const flipped = [];
    for (const s of waiting) if (await perms.state("mcp:" + s).catch(() => "unavailable") === "granted") flipped.push(s);
    flipped.forEach((s) => waiting.delete(s));
    rechecking = false;
    if (flipped.length && onConsent) onConsent(flipped);
  }
  if (perms && onConsent && globalThis.addEventListener) {
    globalThis.addEventListener("focus", recheckConsent);
    globalThis.document?.addEventListener("visibilitychange", recheckConsent);
  }

  // Every read goes through here. Rejections are {code, message, retryable, server}. The gate check and the
  // gate.set run in one synchronous stretch, so of several waiters woken together only the first claims it.
  async function call(server, tool, input, { refresh = false, cache: c } = {}) {
    if (!mcp) throw { code: "server_not_connected", server };
    const t0 = Date.now();
    while (!canStartCall(server, ok, gate, Date.now() - t0, gateMaxWaitMs))
      await Promise.race([[...gate.values()][0].catch(() => {}), sleep(Math.max(1, gateMaxWaitMs - (Date.now() - t0)))]);
    const first = !ok.has(server), p = attempt(server, tool, input, refresh, c);
    if (first && !gate.has(server)) gate.set(server, p);
    try { const r = await p; ok.add(server); waiting.delete(server); return r; }
    catch (e) { try { watchConsent(server); } catch {} throw tag(server, e); }
    finally { if (first && gate.get(server) === p) gate.delete(server); }
  }

  // The Allow button: ask for this server's consent (one dialog), then run `probe` again. Once declined or turned
  // off, asking shows no dialog for the rest of the page load: then open the Permissions panel instead.
  async function allow(server, probe) {
    if (perms) {
      const name = "mcp:" + server, st = await perms.state(name).catch(() => null);
      const off = (st === "denied" || st === "unavailable") && typeof perms.manage === "function";
      try { await (off ? perms.manage() : perms.request([name])); } catch {}
    }
    return probe ? probe() : undefined;
  }

  return { call, allow, recheckConsent, watchConsent, ok };
}
