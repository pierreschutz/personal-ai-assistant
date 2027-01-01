import test from "node:test";
import assert from "node:assert/strict";
import { fmtMoney, fmtMoneyRange, fmtSigned, fmtPct, fmtNum, isoDay, fmtDate, fmtDateY, fmtMonth, fmtMonthShort, fmtMonthLong, ymd, fmtWeekday, fmtClock, fmtAgo } from "./format.mjs";

test("fmtMoney: whole dollars, short form, cents, a real minus sign, a dash for no number", () => {
  assert.equal(fmtMoney(1234.56), "$1,235");
  assert.equal(fmtMoney(-1234.56), "−$1,235");
  assert.equal(fmtMoney(1234.5, { cents: true }), "$1,234.50");
  assert.equal(fmtMoney(0), "$0");
  assert.equal(fmtMoney(-0.2), "$0");
  for (const none of [null, undefined, NaN, Infinity]) assert.equal(fmtMoney(none), "—");
});

test("fmtMoney compact: rounds first, then picks the unit", () => {
  for (const [n, text] of [[10, "$10"], [999.6, "$1.0k"], [12500, "$12.5k"], [999960, "$1.0M"], [2000000, "$2.0M"], [-12500, "−$12.5k"]])
    assert.equal(fmtMoney(n, { compact: true }), text);
});

test("fmtMoneyRange: a dash between positive ends, `to` beside a minus sign, the point without a range", () => {
  assert.equal(fmtMoneyRange(125, [100, 150]), "$100–$150");
  assert.equal(fmtMoneyRange(75, [-50, 200]), "−$50 to $200");
  assert.equal(fmtMoneyRange(125, undefined), "$125");
  assert.equal(fmtMoneyRange(125, [1]), "$125");
  assert.equal(fmtMoneyRange(125, [-0.3, 250]), "$0–$250");
});

test("fmtSigned, fmtPct, fmtNum", () => {
  assert.deepEqual([10, -10, 0, null].map((n) => fmtSigned(n)), ["+$10", "−$10", "$0", "—"]);
  assert.equal(fmtPct(0.1234), "12.3%");
  assert.equal(fmtPct(0.1284, 0), "13%");
  assert.equal(fmtPct(null), "—");
  assert.equal(fmtNum(1234.5), "1,234.5");
});

test("calendar dates are never moved by a time zone", () => {
  assert.equal(isoDay("2027-01-05T18:00:00Z"), "2027-01-05");
  assert.equal(fmtDate("2027-01-05"), "Jan 5");
  assert.equal(fmtDateY("2027-01-05", 2027), "Jan 5");
  assert.equal(fmtDateY("2027-01-05", 2028), "Jan 5, 2027");
  assert.deepEqual([fmtMonth, fmtMonthShort, fmtMonthLong].map((f) => f("2027-02-01")), ["Feb 2027", "Feb", "February 2027"]);
});

test("moments are shown in Los Angeles time, or the zone asked for", () => {
  const evening = Date.parse("2027-01-06T03:00:00Z");
  assert.equal(ymd(evening), "2027-01-05");
  assert.equal(ymd(evening, "UTC"), "2027-01-06");
  assert.equal(fmtWeekday(evening), "Tue, Jan 5");
  assert.equal(fmtWeekday(null), "");
  assert.equal(fmtClock(evening), "7:00 PM");
});

test("fmtAgo", () => {
  const now = Date.parse("2027-01-30T18:00:00Z"), ago = (seconds) => fmtAgo(now - seconds * 1000, now);
  assert.deepEqual([30, -30, 720, 3 * 3600, 2 * 86400, 20 * 86400].map(ago), ["just now", "just now", "12 min ago", "3 h ago", "2 d ago", "Jan 10"]);
  assert.equal(fmtAgo(null, now), "");
});
