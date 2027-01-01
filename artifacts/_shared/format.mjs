// Shared display formats for Bob's claude.ai artifacts: money, signed amounts, percentages, dates, "x min ago".
// Pure: no DOM, no network; time-relative formats take `now` (defaults to Date.now()). A missing or non-finite
// number formats as "—". ISO dates (YYYY-MM-DD) are read as calendar dates, never shifted by timezone.
// Usage and publishing: docs/task-board.md.

export const TZ = "America/Los_Angeles";
export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const finite = (n) => typeof n === "number" && Number.isFinite(n);

// ---------- numbers ----------
// "$12,500", "−$1,250"; compact: "$12.5k", "$2.0M", "$300"; cents: "$19.90".
export function fmtMoney(n, { compact = false, cents = false } = {}) {
  if (!finite(n)) return "—";
  const a = Math.abs(n);
  let body;
  if (compact) {
    // Round first, then promote the unit if rounding reached 1000.
    let i = Math.min(3, Math.max(0, Math.floor(Math.log10(a) / 3)));
    const round = (u) => (u === 0 ? Math.round(a) : Math.round((a / 1000 ** u) * 10) / 10);
    let r = round(i);
    if (r >= 1000 && i < 3) r = round(++i);
    body = i === 0 ? r.toLocaleString("en-US") : `${r.toFixed(1)}${"kMB"[i - 1]}`;
  } else body = cents ? a.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : Math.round(a).toLocaleString("en-US");
  return `${n < 0 && /[1-9]/.test(body) ? "−" : ""}$${body}`;   // after rounding: never "−$0"
}

// A provisional figure shows its band, never the point: "$100–$150"; no band falls back to the point.
// A band with a negative end (a balance that may flip to a refund) reads "−$50 to $200": a dash beside a minus misreads.
export function fmtMoneyRange(point, range, opts) {
  if (Array.isArray(range) && range.length === 2 && range.every(Number.isFinite)) {
    const [lo, hi] = range.map((x) => fmtMoney(x, opts));
    return `${lo}${(lo + hi).includes("−") ? " to " : "–"}${hi}`;
  }
  return fmtMoney(point, opts);
}

// "+$1,200", "−$300", "$0".
export const fmtSigned = (n, opts) => (finite(n) && n > 0 ? "+" : "") + fmtMoney(n, opts);

// A ratio as a percentage: fmtPct(0.4123) "41.2%", fmtPct(0.4123, 0) "41%".
export const fmtPct = (v, digits = 1) => (finite(v) ? (v * 100).toFixed(digits) + "%" : "—");

export const fmtNum = (v) => (finite(v) ? v.toLocaleString("en-US") : "—");

// ---------- dates ----------
// The YYYY-MM-DD part of an ISO date or timestamp ("" for nothing).
export const isoDay = (v) => String(v ?? "").slice(0, 10);

// "Oct 30".
export function fmtDate(iso) {
  const [, m, d] = iso.split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}`;
}

// "Oct 30, 2025", with the year left out when it equals refYear (pass null to always show it).
export function fmtDateY(iso, refYear) {
  const y = Number(iso.slice(0, 4));
  return y === refYear ? fmtDate(iso) : `${fmtDate(iso)}, ${y}`;
}

export const fmtMonth = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`; // "Oct 2026"
export const fmtMonthShort = (iso) => MONTHS[Number(iso.slice(5, 7)) - 1]; // "Oct"
export const fmtMonthLong = (iso) => `${MONTH_NAMES[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`; // "October 2026"

// A moment as the calendar date in tz: "2026-10-30".
export function ymd(ms, tz = TZ) {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" })
      .formatToParts(ms).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}

const toMs = (ts) => (typeof ts === "number" ? ts : Date.parse(ts));

// A timestamp as "Fri, Oct 30" in tz ("" for nothing).
export const fmtWeekday = (ts, tz = TZ) =>
  ts ? new Date(toMs(ts)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: tz }) : "";

// A timestamp as "11:40 AM" in tz.
export const fmtClock = (ts, tz = TZ) =>
  new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz }).format(toMs(ts));

// "just now", "12 min ago", "3 h ago", "2 d ago", then the date ("Oct 12") past a week.
export function fmtAgo(ts, now = Date.now(), tz = TZ) {
  if (!ts) return "";
  const t = toMs(ts), s = Math.max(0, (now - t) / 1000);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.round(s / 86400)} d ago`;
  return new Date(t).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: tz });
}
