// Node tests for the pure helpers in the panel module. Run by tests/test_panel_helpers.py.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const panelPath = process.argv[2];
const {
  nextOccurrence, daysUntil, countdownText, milestoneText, upcomingDates, relativeTime,
  displayNameError, shortDeviceId,
} = await import(pathToFileURL(panelPath).href);

const ymd = (d) => [d.getFullYear(), d.getMonth() + 1, d.getDate()];

// 29 February falls on 28 February in a non-leap year, and on 29 February in a leap year.
assert.deepEqual(ymd(nextOccurrence(2, 29, new Date(2027, 0, 10))), [2027, 2, 28]);
assert.deepEqual(ymd(nextOccurrence(2, 29, new Date(2028, 0, 10))), [2028, 2, 29]);

// Same day is today; a past date rolls into next year; year-end wraps.
const dec17 = new Date(2026, 11, 17, 21, 30);
assert.deepEqual(ymd(nextOccurrence(12, 17, dec17)), [2026, 12, 17]);
assert.equal(daysUntil(nextOccurrence(12, 17, dec17), dec17), 0);
assert.deepEqual(ymd(nextOccurrence(12, 16, dec17)), [2027, 12, 16]);
assert.deepEqual(ymd(nextOccurrence(1, 12, dec17)), [2027, 1, 12]);
assert.equal(daysUntil(nextOccurrence(1, 12, dec17), dec17), 26);

assert.equal(countdownText(0), "Today");
assert.equal(countdownText(1), "Tomorrow");
assert.equal(countdownText(26), "In 26 days");

assert.equal(milestoneText("birthday", 2016, 2027), "Turns 11");
assert.equal(milestoneText("anniversary", 1994, 2026), "32 years");
assert.equal(milestoneText("other", 2025, 2026), "1 year");
assert.equal(milestoneText("birthday", null, 2026), "");
assert.equal(milestoneText("birthday", 2030, 2026), "");

const dates = [
  { id: "a", name: "Later", kind: "birthday", month: 3, day: 1, year: null },
  { id: "b", name: "Gone", kind: "birthday", month: 12, day: 18, year: null, deleted: true },
  { id: "c", name: "Soon", kind: "anniversary", month: 12, day: 20, year: 1994 },
  { id: "d", name: "Today", kind: "other", month: 12, day: 17, year: null },
];
const up = upcomingDates(dates, dec17, 2);
assert.deepEqual(up.map((u) => u.date.id), ["d", "c"]);
assert.deepEqual(up.map((u) => u.days), [0, 3]);
assert.equal(upcomingDates(null, dec17).length, 0);

const now = new Date("2026-12-17T12:00:00Z");
assert.equal(relativeTime("2026-12-17T11:59:30Z", now), "just now");
assert.equal(relativeTime("2026-12-17T11:55:00Z", now), "5 min ago");
assert.equal(relativeTime("2026-12-17T09:00:00Z", now), "3 h ago");
assert.equal(relativeTime("2026-12-15T12:00:00Z", now), "2 days ago");
assert.equal(relativeTime(null, now), "");
assert.equal(relativeTime("not a date", now), "");

assert.equal(displayNameError(""), "Enter a name.");
assert.equal(displayNameError("   "), "Enter a name.");
assert.equal(displayNameError("Den"), "");
assert.equal(displayNameError("a".repeat(40)), "");
assert.equal(displayNameError("a".repeat(41)), "Use 40 characters or fewer.");
assert.equal(displayNameError("  Den  "), "");

assert.equal(shortDeviceId("0f8fad5b-d9cb-469f-a165-70867728950e"), "950e");
assert.equal(shortDeviceId("3F2A-9C1B"), "9c1b");
assert.equal(shortDeviceId(""), "");
assert.equal(shortDeviceId(null), "");
assert.equal(shortDeviceId(12345), "");

console.log("panel helpers ok");
