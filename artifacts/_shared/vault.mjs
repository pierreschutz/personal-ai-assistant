// Vault files for Bob's claude.ai artifacts: reading Alex's private-docs repo through the GitHub connector,
// refusing files marked `sensitive: true`, and rendering their markdown. createVault() wraps a connectors `call`
// (connectors.mjs) with an optional path allowlist and a 5-minute cache; the parsers and the renderer are pure
// and tested in vault.test.mjs. Usage: docs/task-board.md.
import { payloadOf } from "./connectors.mjs";
import { esc } from "./html.mjs";

// ---------- pure helpers ----------
// File text from a get_file_contents result: a resource block, a text block (not the "successfully downloaded"
// status line), a base64 body, or a plain string. null when none of those carries text.
export function fileText(raw) {
  if (raw == null) return null;
  if (typeof raw === "string") return raw;
  const p = raw.payload;
  if (p && typeof p === "object" && typeof p.content === "string" && p.encoding === "base64") {
    const t = fileText(p);
    if (t != null) return t;
  }
  if (Array.isArray(raw.content)) {
    for (const b of raw.content) if (b && b.resource && typeof b.resource.text === "string") return b.resource.text;
    for (const b of raw.content) {
      if (b && b.type === "text" && typeof b.text === "string" && !b.text.startsWith("successfully downloaded")) return b.text;
    }
    return null;
  }
  if (typeof raw.content === "string" && raw.encoding === "base64") {
    try {
      const bin = atob(raw.content.replace(/\s/g, ""));
      return new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
    } catch { return null; }
  }
  return typeof raw.text === "string" ? raw.text : null;
}

// Entry names in a directory listing (an array of {name, type}, as payload, JSON text, or text to scan): files by
// default, folders with type "dir". The regex fallback can't tell them apart and returns every name.
export function listingNames(raw, type = "file") {
  const files = (a) => a.filter((e) => e && e.name && (e.type === type || (type === "file" && e.type === undefined))).map((e) => e.name);
  if (Array.isArray(raw)) return files(raw);
  const p = payloadOf(raw);
  if (Array.isArray(p)) return files(p);
  const texts = Array.isArray(raw?.content) ? raw.content.map((b) => b?.resource?.text ?? b?.text).filter((t) => typeof t === "string") : [String(raw ?? "")];
  for (const t of texts) { try { const v = JSON.parse(t); if (Array.isArray(v)) return files(v); } catch {} }
  return texts.flatMap((t) => [...t.matchAll(/"name"\s*:\s*"([^"]+)"/g)].map((x) => x[1]));
}

// A [[wiki link]] target as a vault path (".md" added when there is no extension), or null when it is not safe
// to open: no folder, traversal, encoded or odd characters, or a journal file (journals open per session only).
export function wikiTarget(inner) {
  const p = String(inner).split("|")[0].trim();
  if (!p.includes("/") || p.includes("\\") || p.includes("\u0000") || p.includes("%")) return null;
  const segs = p.split("/");
  if (segs.some((g) => g === "" || g === "." || g === ".." || g.includes(".."))) return null;
  if (p.toLowerCase().startsWith("notes/journal/")) return null;
  const base = p.slice(p.lastIndexOf("/") + 1);
  if (!base.includes(".")) return p + ".md";
  return p.endsWith(".md") ? p : null;
}

const FM = /^---\r?\n([\s\S]*?)\r?\n---[ \t]*(?:\r?\n|$)/;

export function stripFrontmatter(text) {
  return String(text || "").replace(FM, "");
}

// The as_of (else updated) date from a file's frontmatter, as YYYY-MM-DD, or null.
export function frontmatterDate(text) {
  const m = String(text || "").match(FM);
  if (!m) return null;
  for (const key of ["as_of", "updated"]) {
    const d = m[1].match(new RegExp(`^${key}:\\s*["']?(\\d{4}-\\d{2}-\\d{2})`, "m"));
    if (d) return d[1];
  }
  return null;
}

// `sensitive: true` in the frontmatter (never anywhere else in the file).
export function isSensitive(text) {
  const m = String(text || "").match(FM);
  return !!m && /^sensitive:\s*true\s*$/m.test(m[1]);
}


// One line of markdown as safe HTML: code, [[wiki links]] (data-vault), https links, bold, italics. A relative
// link (another vault file) keeps its label only. Everything else is escaped.
function inlineMd(raw) {
  const stash = [];
  const hold = (html) => `\u0000${stash.push(html) - 1}\u0000`;
  let s = esc(String(raw ?? "").replace(/\u0000/g, ""));
  s = s.replace(/`([^`]+)`/g, (_, c) => hold(`<code>${c}</code>`));
  s = s.replace(/\[\[([^\]]+)\]\]/g, (_, inner) => {
    const t = wikiTarget(inner);
    const label = inner.includes("|") ? inner.slice(inner.indexOf("|") + 1) : inner;
    return t ? hold(`<a href="#" data-vault="${t}">${label}</a>`) : hold(label);
  });
  s = s.replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,
    (_, t, u) => hold(`<a href="${u}" target="_blank" rel="noopener">${t}</a>`));
  s = s.replace(/\[([^\]]+)\]\((?!https?:)[^)\s]+\)/g, "$1");
  s = s.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*\w])\*([^*\s][^*]*?)\*(?![*\w])/g, "$1<i>$2</i>")
    .replace(/(^|[^_\w])_([^_\s][^_]*?)_(?![_\w])/g, "$1<i>$2</i>");
  while (s.includes("\u0000")) s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => stash[i]);
  return s;
}

// Inline markdown plus ~~strikethrough~~ (dropped goals, struck items).
export function inlineMarkdown(raw) {
  return inlineMd(raw).replace(/~~([^~]+)~~/g, "<s>$1</s>");
}

// A vault markdown file as HTML: frontmatter dropped, headings as h4, nested bullet lists, pipe tables
// (wrapped in div.tbl > table.t), paragraphs. Safe for innerHTML: every text run goes through inlineMd.
export function renderMarkdown(src) {
  const out = [];
  let depth = -1, table = null;
  const closeLists = () => { while (depth >= 0) { out.push("</li></ul>"); depth--; } };
  const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
  const closeTable = () => {
    if (!table) return;
    const [head, ...body] = table;
    out.push(`<div class="tbl"><table class="t"><thead><tr>${head.map((c) => `<th>${inlineMd(c)}</th>`).join("")}</tr></thead><tbody>`
      + body.map((r) => `<tr>${r.map((c) => `<td>${inlineMarkdown(c)}</td>`).join("")}</tr>`).join("")
      + "</tbody></table></div>");
    table = null;
  };
  for (const line of stripFrontmatter(src).split("\n")) {
    if (line.trim().startsWith("|")) {
      closeLists();
      const c = cells(line);
      if (table && c.every((x) => /^:?-{3,}:?$/.test(x))) continue;
      (table ||= []).push(c);
      continue;
    }
    closeTable();
    const b = line.match(/^( *)[-*]\s+(.*)/);
    if (b) {
      const target = Math.min(Math.floor(b[1].length / 2), depth + 1);
      if (depth < 0) { out.push("<ul>"); depth = 0; }
      else if (target > depth) { out.push("<ul>"); depth++; }
      else { while (depth > target) { out.push("</li></ul>"); depth--; } out.push("</li>"); }
      out.push(`<li>${inlineMd(b[2])}`);
      continue;
    }
    closeLists();
    if (!line.trim()) continue;
    const h = line.match(/^#{1,6}\s+(.*)/);
    out.push(h ? `<h4>${inlineMd(h[1])}</h4>` : `<p>${inlineMd(line)}</p>`);
  }
  closeLists();
  closeTable();
  return out.join("");
}

// ---------- runtime ----------
/**
 * call: a connectors `call` (createConnectors().call)
 * allow(path): optional allowlist; a path it rejects throws {code: "not_allowed"} before any call
 * allowList(dir): optional separate allowlist for list() (default: allow), so a page can list a folder's file
 *   names without being able to open the files
 * Returns {file(path, {refresh}), list(dir, {refresh, type}), clear()}; list() returns folder names with type "dir". file() throws {code: "sensitive"} for a file
 * marked sensitive, so its text never reaches the page; callers show errText/sectionError for it.
 */
export function createVault({ call, server = "github", owner = "alexmoreau", repo = "private-docs", ttl = 300000, allow = null, allowList = null }) {
  const cache = new Map();
  const check = (ok, path) => {
    if (ok && !ok(path)) throw { code: "not_allowed", message: `${path} is not on the allowlist`, server };
  };
  const guard = (path) => check(allow, path);
  async function file(path, { refresh = false } = {}) {
    guard(path);
    const hit = cache.get(path);
    if (!refresh && hit && Date.now() - hit.at < ttl) return hit.text;
    const text = fileText(await call(server, "get_file_contents", { owner, repo, path }, { refresh }));
    if (text == null) throw { code: "tool_error", message: "empty or unreadable file", server };
    if (isSensitive(text)) throw { code: "sensitive", message: "sensitive file", server };
    cache.set(path, { text, at: Date.now() });
    return text;
  }
  // File names in a directory. An answer that holds no listing at all throws rather than reading as empty.
  async function list(dir, { refresh = false, type = "file" } = {}) {
    check(allowList || allow, dir.replace(/\/$/, ""));
    const raw = await call(server, "get_file_contents", { owner, repo, path: dir }, { refresh });
    const names = listingNames(raw, type);
    const blocks = Array.isArray(raw?.content) ? raw.content.map((b) => b?.resource?.text ?? b?.text) : [];
    const isListing = Array.isArray(raw) || Array.isArray(payloadOf(raw)) || blocks.some((t) => /^\s*\[/.test(String(t ?? "")));
    if (!names.length && !isListing) throw { code: "tool_error", message: `unexpected directory listing: ${JSON.stringify(raw)?.slice(0, 160)}`, server };
    return names;
  }
  return { file, list, clear: () => cache.clear() };
}
