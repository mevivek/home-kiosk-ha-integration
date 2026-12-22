// Node tests for the pure helpers in the panel module. Run by tests/test_panel_helpers.py.
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const panelPath = process.argv[2];
const {
  nextOccurrence, daysUntil, countdownText, milestoneText, upcomingDates, relativeTime,
  displayNameError, shortDeviceId, deviceDetailRows, artCellState,
  secondsUntilMidnight, announcementDuration, timeLeft, presenceSensorOptions, weatherEntityOptions,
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

// Presence sensor options: motion, occupancy and presence binary sensors only, None first, by friendly name.
{
  const states = {
    "binary_sensor.b_hall": { attributes: { device_class: "motion", friendly_name: "Hall" } },
    "binary_sensor.a_porch": { attributes: { device_class: "occupancy", friendly_name: "porch" } },
    "binary_sensor.c_desk": { attributes: { device_class: "presence" } },
    "binary_sensor.door": { attributes: { device_class: "door", friendly_name: "Door" } },
    "binary_sensor.plain": { attributes: { friendly_name: "Plain" } },
    "sensor.hall_motion": { attributes: { device_class: "motion", friendly_name: "Not binary" } },
  };
  assert.deepEqual(presenceSensorOptions(states, ""), [
    { value: "", label: "None" },
    { value: "binary_sensor.c_desk", label: "binary_sensor.c_desk" },
    { value: "binary_sensor.b_hall", label: "Hall" },
    { value: "binary_sensor.a_porch", label: "porch" },
  ]);
  // A saved id that is not listed stays as an extra option.
  const kept = presenceSensorOptions(states, "binary_sensor.gone");
  assert.deepEqual(kept[kept.length - 1], { value: "binary_sensor.gone", label: "binary_sensor.gone (not found)" });
  assert.equal(kept.length, 5);
  // A listed saved id is not duplicated; no states is just None.
  assert.equal(presenceSensorOptions(states, "binary_sensor.b_hall").length, 4);
  assert.deepEqual(presenceSensorOptions(undefined, ""), [{ value: "", label: "None" }]);
}

{
  const states = {
    "weather.b_met": { attributes: { friendly_name: "Met Office" } },
    "weather.a_home": { attributes: { friendly_name: "Backyard" } },
    "weather.c_plain": { attributes: {} },
    "sensor.not_weather": { attributes: { friendly_name: "Nope" } },
    "weather.Bad-Id": { attributes: {} },
  };
  const r = weatherEntityOptions(states, "weather.b_met");
  assert.deepEqual(r.options, [
    { value: "", label: "No weather" },
    { value: "weather.a_home", label: "Backyard (weather.a_home)" },
    { value: "weather.b_met", label: "Met Office (weather.b_met)" },
    { value: "weather.c_plain", label: "weather.c_plain" },
  ]);
  // Several entities and no weather.home: nothing suggested, the owner chooses.
  assert.equal(r.suggested, "");
  // weather.home wins among several.
  const withHome = { ...states, "weather.home": { attributes: { friendly_name: "Zed" } } };
  assert.equal(weatherEntityOptions(withHome, "").suggested, "weather.home");
  // The only entity is the suggestion, whatever it is called.
  assert.equal(weatherEntityOptions({ "weather.only": { attributes: {} } }, "").suggested, "weather.only");
  // A saved id that is not listed stays as an extra option; empty saved ("no weather") adds none.
  const kept = weatherEntityOptions(states, "weather.gone").options;
  assert.deepEqual(kept[kept.length - 1], { value: "weather.gone", label: "weather.gone (not found)" });
  assert.equal(kept.length, 5);
  assert.equal(weatherEntityOptions(states, "").options.length, 4);
  assert.equal(weatherEntityOptions(states, "weather.a_home").options.length, 4);
  // No states: just "No weather", no suggestion.
  assert.deepEqual(weatherEntityOptions(undefined, ""), { options: [{ value: "", label: "No weather" }], suggested: "" });
  // Before Home Assistant reports any state, a saved id is kept without being called missing.
  assert.deepEqual(weatherEntityOptions({}, "weather.home").options[1], { value: "weather.home", label: "weather.home" });
}

console.log("panel helpers ok");
