// Node tests for the pure helpers in the panel module. Run by tests/test_panel_helpers.py.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const panelPath = process.argv[2];
const {
  nextOccurrence, daysUntil, countdownText, milestoneText, upcomingDates, relativeTime,
  displayNameError, shortDeviceId, deviceDetailRows, artCellState,
  secondsUntilMidnight, announcementDuration, timeLeft,
  inviteAddress, parseInviteHost, invitePayload, qrPath,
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

// Device details rows.
{
  const now = new Date("2026-12-17T10:00:00Z");
  const full = {
    device_id: "0f8fad5b-d9cb-469f-a165-70867728950e",
    app_version: "1.0",
    registered_at: "2026-12-01T08:00:00Z",
    last_seen: "2026-12-17T09:55:00Z",
    details: { manufacturer: "Acme", model: "Tab 10", os: "Android 16", os_api: 36 },
  };
  const rows = deviceDetailRows(full, now);
  assert.deepEqual(rows.map((r) => r[0]), [
    "Manufacturer", "Model", "OS", "App version", "Device ID", "First registered", "Last seen",
  ]);
  const byLabel = Object.fromEntries(rows);
  assert.equal(byLabel["Manufacturer"], "Acme");
  assert.equal(byLabel["Model"], "Tab 10");
  assert.equal(byLabel["OS"], "Android 16 (API 36)");
  assert.equal(byLabel["App version"], "1.0");
  assert.equal(byLabel["Device ID"], "ending 950e");
  assert.ok(!rows.some((r) => r[1].includes("0f8fad5b")));
  assert.match(byLabel["First registered"], /2026/);
  assert.equal(byLabel["Last seen"], "5 min ago");

  const bare = Object.fromEntries(deviceDetailRows({ device_id: "abcd1234", registered_at: null, last_seen: null }, now));
  for (const k of ["Manufacturer", "Model", "OS", "First registered", "Last seen", "App version"]) {
    assert.equal(bare[k], "Not reported");
  }
  assert.doesNotThrow(() => deviceDetailRows({ device_id: "abcd1234", details: null }, now));
  assert.doesNotThrow(() => deviceDetailRows({ device_id: "abcd1234", details: "oops" }, now));
  assert.doesNotThrow(() => deviceDetailRows(null, now));
  assert.equal(Object.fromEntries(deviceDetailRows({ details: { os_api: 34 } }, now))["OS"], "API 34");
  assert.equal(Object.fromEntries(deviceDetailRows({ details: { os_api: "36" } }, now))["OS"], "Not reported");
  assert.equal(Object.fromEntries(deviceDetailRows({ registered_at: "garbage" }, now))["First registered"], "Not reported");
}

// Art cell state: solemn days have no art; art needs On Home; sparkle adds a note.
assert.deepEqual(artCellState({ art: "none" }, true), { mode: "none", sparkle: false });
assert.deepEqual(artCellState({ art: "none" }, false), { mode: "none", sparkle: false });
assert.deepEqual(artCellState({ art: "sparkle" }, false), { mode: "needs-home", sparkle: true });
assert.deepEqual(artCellState({ art: "sparkle" }, true), { mode: "switch", sparkle: true });
assert.deepEqual(artCellState({ art: "scene" }, true), { mode: "switch", sparkle: false });
assert.deepEqual(artCellState({ art: "scene" }, false), { mode: "needs-home", sparkle: false });
assert.deepEqual(artCellState({}, true), { mode: "switch", sparkle: false });
assert.deepEqual(artCellState({ art: "weird" }, true), { mode: "switch", sparkle: false });
assert.deepEqual(artCellState(null, true), { mode: "switch", sparkle: false });
assert.deepEqual(artCellState(undefined, true), { mode: "switch", sparkle: false });

// Messages: seconds to local midnight (never under a minute), duration choices, time left.
assert.equal(secondsUntilMidnight(new Date(2026, 11, 17, 23, 0, 0)), 3600);
assert.equal(secondsUntilMidnight(new Date(2026, 11, 17, 23, 59, 30)), 60);
assert.equal(secondsUntilMidnight(new Date(2026, 11, 17, 0, 0, 0)), 86400);
assert.equal(secondsUntilMidnight(new Date(2026, 11, 31, 12, 0, 0)), 43200);
const annNow = new Date(2026, 11, 17, 23, 0, 0);
assert.equal(announcementDuration("5m", annNow), 300);
assert.equal(announcementDuration("1h", annNow), 3600);
assert.equal(announcementDuration("midnight", annNow), 3600);
assert.equal(announcementDuration("none", annNow), null);

const at = (secs) => new Date(annNow.getTime() + secs * 1000).toISOString();
assert.equal(timeLeft(null, annNow), "");
assert.equal(timeLeft("garbage", annNow), "");
assert.equal(timeLeft(at(30), annNow), "under a minute");
assert.equal(timeLeft(at(-10), annNow), "under a minute");
assert.equal(timeLeft(at(300), annNow), "5 min");
assert.equal(timeLeft(at(7200), annNow), "2 h");
assert.equal(timeLeft(at(3 * 86400), annNow), "3 days");
assert.equal(timeLeft(at(86400), annNow), "1 day");

// Invite QR helpers.
assert.deepEqual(inviteAddress({ protocol: "http:", hostname: "homeassistant.local", port: "8123" }), { host: "homeassistant.local", port: 8123, tls: false });
assert.deepEqual(inviteAddress({ protocol: "https:", hostname: "ha.example", port: "" }), { host: "ha.example", port: 443, tls: true });
assert.deepEqual(inviteAddress({ protocol: "http:", hostname: "[fd00::1]", port: "8123" }), { host: "fd00::1", port: 8123, tls: false });
assert.deepEqual(parseInviteHost("192.168.1.5", 8123), { host: "192.168.1.5", port: 8123 });
assert.deepEqual(parseInviteHost(" ha.local:8123 ", 80), { host: "ha.local", port: 8123 });
assert.deepEqual(parseInviteHost("[fd00::1]:8123", 80), { host: "fd00::1", port: 8123 });
assert.deepEqual(parseInviteHost("[fd00::1]", 80), { host: "fd00::1", port: 80 });
assert.deepEqual(parseInviteHost("fd00::1", 80), { host: "fd00::1", port: 80 });
for (const bad of ["", "   ", "a b", "ha.local:0", "ha.local:70000", "ha.local:x", "http://ha.local", "ha.local/x", "a@b"]) {
  assert.equal(parseInviteHost(bad, 80), null, bad);
}
assert.equal(
  invitePayload({ host: "fd00::1", port: 8123, tls: false, code: "AbC-_123", role: "writer" }),
  "homekiosk://invite?v=1&host=fd00%3A%3A1&port=8123&tls=0&code=AbC-_123&role=writer",
);
assert.equal(
  invitePayload({ host: "ha.example", port: 443, tls: true, code: "x", role: "read_only" }),
  "homekiosk://invite?v=1&host=ha.example&port=443&tls=1&code=x&role=read_only",
);
const { default: qrcodegen } = await import(new URL("./qrcode.js", pathToFileURL(panelPath)).href);
const sample = invitePayload({ host: "192.168.1.5", port: 8123, tls: false, code: "A".repeat(32), role: "writer" });
const qr = qrcodegen.QrCode.encodeText(sample, qrcodegen.QrCode.Ecc.MEDIUM);
assert.ok(qr.size >= 21 && qr.size <= 61);
const path = qrPath(qr, 2);
assert.equal((path.match(/M/g) || []).length, Array.from({ length: qr.size * qr.size }, (_, i) => qr.getModule(i % qr.size, Math.floor(i / qr.size))).filter(Boolean).length);
assert.ok(path.startsWith("M"));
console.log("panel helpers ok");
