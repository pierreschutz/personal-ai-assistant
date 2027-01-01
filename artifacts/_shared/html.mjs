// HTML escaping for Bob's claude.ai artifacts: one `esc`, and an `html` tagged template that escapes
// every interpolation unless it is already markup (another `html` result or `raw(...)`).

const ENT = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Text → safe for element content and quoted attributes. null/undefined → "". */
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ENT[c]);

/** Markup that `html` inserts as is. Its string form is the markup, so it works with innerHTML,
 *  `+` and template literals. */
export class Html {
  constructor(s) { this.s = String(s); }
  toString() { return this.s; }
}

/** Mark trusted markup (a chart's SVG, renderMarkdown output) so `html` does not escape it. */
export const raw = (s) => (s instanceof Html ? s : new Html(s ?? ""));

function part(v) {
  if (v == null || v === false) return "";
  if (v instanceof Html) return v.s;
  if (Array.isArray(v)) return v.map(part).join("");
  return esc(v);
}

/** html`<td>${name}</td>` escapes `name`; arrays join (items escaped one by one); null, undefined
 *  and false render nothing; nested html`` and raw() pass through. Returns an Html. */
export function html(strings, ...values) {
  let out = strings[0];
  for (let i = 0; i < values.length; i++) out += part(values[i]) + strings[i + 1];
  return new Html(out);
}
