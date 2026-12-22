/* Home Kiosk Home Assistant admin panel. Plain ES module, no external dependencies or URLs. */

const API_VERSION = 1;

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

const DATE_KINDS = [
  ["birthday", "Birthday"],
  ["anniversary", "Anniversary"],
  ["other", "Other"],
];

const DIET_LABELS = [
  ["not_set", "Not set"],
  ["vegetarian", "Vegetarian"],
  ["jain", "Jain"],
  ["eggetarian", "Eggetarian"],
  ["non_vegetarian", "Non-vegetarian"],
  ["vegan", "Vegan"],
];

const DISPLAY_NAME_MAX = 40;

const BACKGROUND_STYLES = [
  ["ATMOSPHERIC", "Atmospheric"],
  ["AURORA", "Ambient aurora"],
  ["MINIMAL", "Minimal gradient"],
];

const CLOCK_STYLES = [
  ["GLASS", "Glass"],
  ["LUMINOUS", "Luminous"],
];

const WEATHER_ENTITY_MAX = 80;

const PAIR_POLL_MS = 3000;
const ANN_POLL_MS = 30000;
const ANN_TEXT_MAX = 200;

const ANN_DURATIONS = [
  ["5m", "5 minutes"],
  ["1h", "1 hour"],
  ["midnight", "Until midnight"],
  ["none", "Until cancelled"],
];

const INVITE_ROLES = [
  ["writer", "Kiosk (can edit family dates and shopping)"],
  ["read_only", "Read-only display"],
];
const INVITE_TTL_S = 300;
const INVITE_ERRORS = {
  limit_exceeded: "Too many open invites. Cancel one first.",
  unauthorized: "Only an administrator can pair a kiosk.",
  not_found: "Home Kiosk is not loaded.",
  invalid_format: "Check the address and try again.",
};

const PAIR_ERRORS = {
  invalid_code: "That code is not waiting. Check the TV.",
  too_many_tvs: "This TV user already has 3 displays.",
  tv_user_inactive: "The Home Kiosk TV user is turned off in Home Assistant.",
  tv_user_not_read_only: "The Home Kiosk TV user must not be an admin or a writer.",
};

const MIC_CORNERS = [
  ["LEFT", "Bottom left"],
  ["RIGHT", "Bottom right"],
];

const TABS = [
  ["dates", "Family dates"],
  ["displays", "Displays"],
  ["festivals", "Festivals"],
  ["household", "Household"],
];

const TOAST_MS = 4000;
const UPCOMING_LIMIT = 4;
const DAY_MS = 86400000;

/* ---------- Pure helpers (exported for tests) ---------- */

function isLeap(year) {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

/** The next date on or after `today` that a yearly (month, day) falls on. 29 Feb falls on 28 Feb in other years. */
export function nextOccurrence(month, day, today) {
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  for (let year = start.getFullYear(); year <= start.getFullYear() + 1; year += 1) {
    const d = month === 2 && day === 29 && !isLeap(year) ? 28 : day;
    const candidate = new Date(year, month - 1, d);
    if (candidate >= start) return candidate;
  }
  return new Date(start.getFullYear() + 1, month - 1, day);
}

/** Whole days from `today` to `target` (both taken at local midnight). */
export function daysUntil(target, today) {
  const a = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  const b = Date.UTC(target.getFullYear(), target.getMonth(), target.getDate());
  return Math.round((b - a) / DAY_MS);
}

export function countdownText(days) {
  if (days === 0) return "Today";
  if (days === 1) return "Tomorrow";
  return `In ${days} days`;
}

/** "Turns 8", "40 years" or "" when there is no year or it is not yet reached. */
export function milestoneText(kind, birthYear, occurrenceYear) {
  if (!birthYear) return "";
  const n = occurrenceYear - birthYear;
  if (n <= 0) return "";
  if (kind === "birthday") return `Turns ${n}`;
  return `${n} ${n === 1 ? "year" : "years"}`;
}

/** The next `limit` live family dates with their occurrence and countdown, soonest first. */
export function upcomingDates(dates, today, limit = UPCOMING_LIMIT) {
  return (dates || [])
    .filter((d) => d && !d.deleted)
    .map((d) => {
      const when = nextOccurrence(d.month, d.day, today);
      return { date: d, when, days: daysUntil(when, today) };
    })
    .sort((a, b) => a.days - b.days || a.date.name.localeCompare(b.date.name))
    .slice(0, limit);
}

/** "" when the trimmed name is 1-40 characters, else a message for the owner. */
export function displayNameError(value) {
  const name = typeof value === "string" ? value.trim() : "";
  if (name.length === 0) return "Enter a name.";
  if (name.length > DISPLAY_NAME_MAX) return "Use 40 characters or fewer.";
  return "";
}

/** The last four characters of a device id (dashes removed, lowercase), to tell displays apart. */
export function shortDeviceId(id) {
  if (typeof id !== "string") return "";
  return id.replace(/-/g, "").slice(-4).toLowerCase();
}

/** "just now", "5 min ago", "3 h ago", "2 days ago", or "" for no time. */
export function relativeTime(iso, now) {
  if (!iso) return "";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return "";
  const s = Math.max(0, Math.round((now.getTime() - then) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const days = Math.round(h / 24);
  return `${days} ${days === 1 ? "day" : "days"} ago`;
}

/** Whole seconds from `now` to the next local midnight, never less than 60. */
export function secondsUntilMidnight(now) {
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  return Math.max(60, Math.ceil((next.getTime() - now.getTime()) / 1000));
}

/** Seconds a message stays up for a duration choice ("5m", "1h", "midnight"), or null for "none". */
export function announcementDuration(choice, now) {
  if (choice === "5m") return 300;
  if (choice === "1h") return 3600;
  if (choice === "midnight") return secondsUntilMidnight(now);
  return null;
}

/** "under a minute", "5 min", "2 h", "3 days", or "" when there is no (valid) end time. */
export function timeLeft(expiresIso, now) {
  if (!expiresIso) return "";
  const end = new Date(expiresIso).getTime();
  if (Number.isNaN(end)) return "";
  const s = Math.round((end - now.getTime()) / 1000);
  if (s < 60) return "under a minute";
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min`;
  const hours = Math.round(m / 60);
  if (hours < 24) return `${hours} h`;
  const days = Math.round(hours / 24);
  return `${days} ${days === 1 ? "day" : "days"}`;
}

/**
 * The address a kiosk should use to reach Home Assistant, from a page location.
 * IPv6 hosts come without brackets. Returns {host, port, tls}.
 */
export function inviteAddress(loc) {
  const tls = loc.protocol === "https:";
  const host = String(loc.hostname || "").replace(/^\[|\]$/g, "");
  const port = loc.port ? Number(loc.port) : tls ? 443 : 80;
  return { host, port, tls };
}

/** Parse "host", "host:port" or "[v6]:port". Returns {host, port} or null when it is not an address. */
export function parseInviteHost(text, defaultPort) {
  const value = String(text || "").trim();
  if (!value || value.length > 253 || /[\s/?#@]/.test(value)) return null;
  let host = value;
  let port = defaultPort;
  const bracket = /^\[([0-9A-Fa-f:.]+)\](?::([0-9]{1,5}))?$/.exec(value);
  if (bracket) {
    host = bracket[1];
    if (bracket[2] !== undefined) port = Number(bracket[2]);
  } else if (/^[0-9A-Fa-f:]*:[0-9A-Fa-f:]*:/.test(value)) {
    host = value;
  } else {
    const plain = /^([^:]+)(?::([0-9]{1,5}))?$/.exec(value);
    if (!plain) return null;
    host = plain[1];
    if (plain[2] !== undefined) port = Number(plain[2]);
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) return null;
  return { host, port };
}

/** The text a new kiosk scans. It holds the one-time invite secret: never log it or show it as text. */
export function invitePayload({ host, port, tls, code, role }) {
  const q = new URLSearchParams({
    v: "1",
    host: String(host),
    port: String(port),
    tls: tls ? "1" : "0",
    code: String(code),
    role: String(role),
  });
  return `homekiosk://invite?${q.toString()}`;
}

/** SVG path data (one square per dark module) for a QR code object from qrcode.js. */
export function qrPath(qr, border = 2) {
  const parts = [];
  for (let y = 0; y < qr.size; y++) {
    for (let x = 0; x < qr.size; x++) {
      if (qr.getModule(x, y)) parts.push(`M${x + border},${y + border}h1v1h-1z`);
    }
  }
  return parts.join("");
}

const NOT_REPORTED = "Not reported";

/** How the Art cell of a catalogue row renders: no art, switch needs On Home, or a usable switch. */
export function artCellState(item, onHome) {
  const art = item ? item.art : undefined;
  if (art === "none") return { mode: "none", sparkle: false };
  return { mode: onHome ? "switch" : "needs-home", sparkle: art === "sparkle" };
}

function reportedText(value) {
  return typeof value === "string" && value.trim() ? value.trim() : NOT_REPORTED;
}

/** [label, value] rows for the "Device details" disclosure. Never throws on missing or odd data. */
export function deviceDetailRows(device, now) {
  const d = device && typeof device === "object" ? device : {};
  const details = d.details && typeof d.details === "object" && !Array.isArray(d.details) ? d.details : {};
  const api = Number.isInteger(details.os_api) ? details.os_api : null;
  const os = typeof details.os === "string" ? details.os.trim() : "";
  let osText = NOT_REPORTED;
  if (os) osText = api !== null ? `${os} (API ${api})` : os;
  else if (api !== null) osText = `API ${api}`;

  const short = shortDeviceId(d.device_id);
  let registered = NOT_REPORTED;
  if (d.registered_at) {
    const when = new Date(d.registered_at);
    if (!Number.isNaN(when.getTime())) {
      registered = when.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
    }
  }
  const seen = relativeTime(d.last_seen, now instanceof Date ? now : new Date());
  return [
    ["Manufacturer", reportedText(details.manufacturer)],
    ["Model", reportedText(details.model)],
    ["OS", osText],
    ["App version", reportedText(d.app_version)],
    ["Device ID", short ? `ending ${short}` : NOT_REPORTED],
    ["First registered", registered],
    ["Last seen", seen || NOT_REPORTED],
  ];
}

/* ---------- DOM helpers ---------- */

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

/** Element builder: props are set as properties when the element has one, else as attributes. */
function h(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = String(value);
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key in node && !key.includes("-") && key !== "list") node[key] = value;
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const ICONS = {
  refresh: "M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7",
  plus: "M12 5v14M5 12h14",
  edit: "M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4",
  trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  tablet: "M7 3h10a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM11 18h2",
  tv: "M3 5h18v12H3zM8 21h8M12 17v4",
  close: "M6 6l12 12M18 6L6 18",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
  alert: "M12 9v4M12 16.5v.5M12 3l10 18H2z",
  check: "M5 12.5l4.5 4.5L19 7.5",
  menu: "M4 7h16M4 12h16M4 17h16",
  chevron: "M9 6l6 6-6 6",
};

const iconCache = new Map();

/** An inline SVG icon. Built by the HTML parser from the fixed paths above (no caller input). */
function icon(name) {
  if (!iconCache.has(name)) {
    const markup = `<svg viewBox="0 0 24 24" aria-hidden="true" class="icon"><path d="${ICONS[name] || ""}"></path></svg>`;
    const doc = new DOMParser().parseFromString(markup, "text/html");
    iconCache.set(name, doc.body.firstElementChild);
  }
  return document.importNode(iconCache.get(name), true);
}

function options(select, pairs, value) {
  for (const [val, label] of pairs) {
    select.appendChild(h("option", { value: val, text: label }));
  }
  if (value !== undefined) select.value = value;
  return select;
}

function uuid4() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID().toLowerCase();
  }
  const bytes = new Uint8Array(16);
  globalThis.crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10).join("")}`;
}

function initials(name) {
  const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
  return (parts.slice(0, 2).map((p) => p[0]).join("") || "?").toUpperCase();
}

function kindLabel(kind) {
  const found = DATE_KINDS.find(([k]) => k === kind);
  return found ? found[1] : String(kind);
}

const STYLE = `
  :host {
    --hk-accent: #f4a93c;
    --hk-accent-ink: #8a5300;
    --hk-on-accent: #241600;
    --hk-rose: #c2506a;
    --hk-radius-lg: 18px;
    --hk-radius: 10px;
    --hk-serif: ui-serif, "Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif;
    --hk-sans: var(--ha-font-family-body, var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif));
    --hk-surface: var(--card-background-color, #ffffff);
    --hk-sunken: var(--secondary-background-color, #f2f2f2);
    --hk-line: var(--divider-color, rgba(0, 0, 0, 0.12));
    --hk-text: var(--primary-text-color, #1d1d1d);
    --hk-muted: var(--secondary-text-color, #6b6b6b);
    --hk-error: var(--error-color, #db4437);
    --hk-success: var(--success-color, #43a047);
    display: block;
    min-height: 100vh;
    box-sizing: border-box;
    background: var(--primary-background-color, #fafafa);
    color: var(--hk-text);
    font-family: var(--hk-sans);
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  :host([dark]) {
    --hk-accent-ink: #f4a93c;
    --hk-rose: #e48aa0;
  }
  *, *::before, *::after { box-sizing: border-box; }
  [hidden] { display: none !important; }
  .page {
    max-width: 1040px;
    margin: 0 auto;
    padding: 28px 28px 64px;
  }
  .icon {
    width: 20px;
    height: 20px;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.8;
    stroke-linecap: round;
    stroke-linejoin: round;
    flex: none;
  }
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    white-space: nowrap;
  }

  /* Header */
  .masthead {
    display: flex;
    align-items: flex-start;
    gap: 16px;
  }
  .masthead .titles { flex: 1; min-width: 0; }
  h1 {
    margin: 0;
    font-family: var(--hk-serif);
    font-weight: 400;
    font-size: 40px;
    line-height: 1.05;
    letter-spacing: -0.01em;
  }
  .lede {
    margin: 6px 0 0;
    color: var(--hk-muted);
    max-width: 60ch;
  }
  .masthead-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    padding-top: 4px;
  }
  .live {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    height: 32px;
    padding: 0 12px;
    border-radius: 999px;
    border: 1px solid var(--hk-line);
    color: var(--hk-muted);
    font-size: 13px;
    white-space: nowrap;
  }
  .live::before {
    content: "";
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--hk-muted);
  }
  .live.on::before { background: var(--hk-success); }
  .live.off { color: var(--hk-error); border-color: color-mix(in srgb, var(--hk-error) 40%, transparent); }
  .live.off::before { background: var(--hk-error); }

  /* Upcoming: the one bold element */
  .upcoming {
    margin: 28px 0 8px;
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    border-top: 1px solid var(--hk-line);
    border-bottom: 1px solid var(--hk-line);
  }
  .upcoming .when {
    padding: 18px 20px 18px 0;
    min-width: 0;
  }
  .upcoming .when + .when {
    padding-left: 20px;
    border-left: 1px solid var(--hk-line);
  }
  .upcoming .num {
    display: flex;
    align-items: baseline;
    gap: 8px;
    font-family: var(--hk-serif);
    font-variant-numeric: lining-nums tabular-nums;
    line-height: 1;
  }
  .upcoming .num b {
    font-weight: 400;
    font-size: 52px;
    letter-spacing: -0.02em;
  }
  .upcoming .num span {
    font-size: 18px;
    color: var(--hk-muted);
  }
  .upcoming .when.soon .num b { color: var(--hk-accent-ink); }
  .upcoming .who {
    margin-top: 10px;
    font-weight: 500;
    font-size: 15px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .upcoming .what {
    color: var(--hk-muted);
    font-size: 13px;
  }
  .upcoming .what .count { color: var(--hk-text); }
  .upcoming .when.soon .what .count { color: var(--hk-accent-ink); font-weight: 500; }
  .upcoming-empty {
    margin: 28px 0 8px;
    padding: 22px 0;
    border-top: 1px solid var(--hk-line);
    border-bottom: 1px solid var(--hk-line);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .upcoming-empty p { margin: 0; color: var(--hk-muted); }
  .upcoming-empty strong {
    display: block;
    color: var(--hk-text);
    font-family: var(--hk-serif);
    font-weight: 400;
    font-size: 24px;
  }

  /* Tabs */
  .tabs {
    display: flex;
    gap: 4px;
    margin: 24px 0 20px;
    border-bottom: 1px solid var(--hk-line);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .tabs::-webkit-scrollbar { display: none; }
  .tabs-wrap.fade-end {
    -webkit-mask-image: linear-gradient(to right, #000 calc(100% - 36px), transparent);
    mask-image: linear-gradient(to right, #000 calc(100% - 36px), transparent);
  }
  .tabs-wrap.fade-start {
    -webkit-mask-image: linear-gradient(to left, #000 calc(100% - 36px), transparent);
    mask-image: linear-gradient(to left, #000 calc(100% - 36px), transparent);
  }
  .tabs-wrap.fade-start.fade-end {
    -webkit-mask-image: linear-gradient(to right, transparent, #000 36px, #000 calc(100% - 36px), transparent);
    mask-image: linear-gradient(to right, transparent, #000 36px, #000 calc(100% - 36px), transparent);
  }
  .tab {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 12px 14px;
    background: none;
    border: 0;
    border-radius: 8px 8px 0 0;
    color: var(--hk-muted);
    font: inherit;
    font-weight: 500;
    cursor: pointer;
    white-space: nowrap;
    flex: none;
  }
  .tab:hover { color: var(--hk-text); }
  .tab[aria-selected="true"] { color: var(--hk-text); }
  .tab[aria-selected="true"]::after {
    content: "";
    position: absolute;
    left: 10px;
    right: 10px;
    bottom: -1px;
    height: 3px;
    border-radius: 3px 3px 0 0;
    background: var(--hk-accent);
  }
  .tab .count {
    min-width: 20px;
    padding: 0 6px;
    border-radius: 999px;
    background: var(--hk-sunken);
    font-size: 12px;
    line-height: 20px;
    text-align: center;
    font-variant-numeric: tabular-nums;
  }

  /* Sections */
  .stack { display: grid; gap: 20px; }
  .section {
    background: var(--hk-surface);
    border: 1px solid var(--hk-line);
    border-radius: var(--hk-radius-lg);
    padding: 20px 22px;
  }
  .section-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
  }
  .section-head .hint { margin-top: 2px; }
  h2 {
    margin: 0;
    font-size: 17px;
    font-weight: 600;
    line-height: 1.3;
  }
  h3 {
    margin: 0;
    font-size: 15px;
    font-weight: 600;
  }
  .hint {
    margin: 0;
    color: var(--hk-muted);
    font-size: 13px;
    max-width: 68ch;
  }
  .month {
    margin: 22px 0 6px;
    font-family: var(--hk-serif);
    font-size: 19px;
    font-weight: 400;
    color: var(--hk-muted);
  }
  .month:first-child { margin-top: 0; }

  /* Controls */
  button { font: inherit; }
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 38px;
    padding: 0 16px;
    border-radius: var(--hk-radius);
    border: 1px solid transparent;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
  }
  .btn .icon { width: 18px; height: 18px; }
  .btn.primary { background: var(--hk-accent); color: var(--hk-on-accent); }
  .btn.primary:hover { background: color-mix(in srgb, var(--hk-accent) 88%, black); }
  .btn.quiet {
    background: transparent;
    color: var(--hk-text);
    border-color: var(--hk-line);
  }
  .btn.quiet:hover { background: var(--hk-sunken); }
  .btn.danger-text {
    background: transparent;
    color: var(--hk-error);
    padding: 0 10px;
  }
  .btn.danger-text:hover { background: color-mix(in srgb, var(--hk-error) 10%, transparent); }
  .btn:disabled { opacity: 0.45; cursor: default; }
  .icon-btn {
    display: inline-grid;
    place-items: center;
    width: 38px;
    height: 38px;
    padding: 0;
    border-radius: var(--hk-radius);
    border: 1px solid transparent;
    background: transparent;
    color: var(--hk-muted);
    cursor: pointer;
  }
  .icon-btn:hover { background: var(--hk-sunken); color: var(--hk-text); }
  .icon-btn.danger:hover { color: var(--hk-error); }
  .icon-btn.bordered { border-color: var(--hk-line); }

  :is(button, input, select, .choice, .swatch):focus-visible,
  .choice:has(input:focus-visible),
  .swatch:has(input:focus-visible) {
    outline: 2px solid var(--hk-accent);
    outline-offset: 2px;
  }

  input[type="text"], input[type="number"], input[type="time"], input[type="search"], select {
    width: 100%;
    min-height: 40px;
    padding: 8px 12px;
    font: inherit;
    color: var(--hk-text);
    background: var(--hk-surface);
    border: 1px solid var(--hk-line);
    border-radius: var(--hk-radius);
    color-scheme: inherit;
  }
  :host([dark]) input, :host([dark]) select { color-scheme: dark; }
  input:hover, select:hover { border-color: color-mix(in srgb, var(--hk-text) 35%, transparent); }
  input:focus, select:focus { border-color: var(--hk-accent); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--hk-accent) 25%, transparent); }
  input:user-invalid { border-color: var(--hk-error); }
  .field { display: grid; gap: 6px; min-width: 0; }
  .field > .label, .switch-row > .label { font-size: 13px; font-weight: 500; }
  .switch-row { min-height: 40px; }
  .field > .label .opt { color: var(--hk-muted); font-weight: 400; }
  .field .note { font-size: 12.5px; color: var(--hk-muted); }
  .field .note.warn { color: var(--hk-accent-ink); }
  .field .note.bad { color: var(--hk-error); }

  /* Segmented radios */
  .segmented {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 4px;
    padding: 4px;
    border-radius: 12px;
    background: var(--hk-sunken);
    border: 0;
    margin: 0;
    min-width: 0;
    justify-self: start;
  }
  .choice {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    cursor: pointer;
    color: var(--hk-muted);
    font-weight: 500;
    font-size: 13px;
  }
  .choice input { position: absolute; opacity: 0; pointer-events: none; }
  .choice:has(input:checked) {
    background: var(--hk-surface);
    color: var(--hk-text);
    box-shadow: 0 0 0 1px var(--hk-line);
  }
  .choice:hover { color: var(--hk-text); }

  /* Switch */
  .switch-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    cursor: pointer;
  }
  input.switch {
    appearance: none;
    -webkit-appearance: none;
    flex: none;
    position: relative;
    width: 40px;
    height: 24px;
    margin: 0;
    border-radius: 999px;
    background: color-mix(in srgb, var(--hk-text) 22%, transparent);
    cursor: pointer;
    transition: background-color 120ms ease;
  }
  input.switch::after {
    content: "";
    position: absolute;
    top: 3px;
    left: 3px;
    width: 18px;
    height: 18px;
    border-radius: 50%;
    background: #ffffff;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
    transition: transform 120ms ease;
  }
  input.switch:checked { background: var(--hk-accent); }
  input.switch:checked::after { transform: translateX(16px); }
  @media (prefers-reduced-motion: reduce) {
    input.switch, input.switch::after { transition: none; }
  }

  /* Family dates */
  .date-list { display: grid; }
  .date-row {
    display: grid;
    grid-template-columns: 56px minmax(0, 1fr) auto auto;
    align-items: center;
    gap: 14px;
    padding: 10px 0;
    border-top: 1px solid var(--hk-line);
  }
  .month + .date-list .date-row:first-child { border-top: 0; }
  .day {
    display: grid;
    justify-items: center;
    line-height: 1;
  }
  .day b {
    font-family: var(--hk-serif);
    font-weight: 400;
    font-size: 30px;
    font-variant-numeric: lining-nums tabular-nums;
  }
  .day i {
    margin-top: 6px;
    width: 18px;
    height: 3px;
    border-radius: 3px;
    background: var(--hk-muted);
  }
  .day i.birthday { background: var(--hk-accent); }
  .day i.anniversary { background: var(--hk-rose); }
  .date-name { font-weight: 500; font-size: 15px; overflow-wrap: anywhere; }
  .date-meta { color: var(--hk-muted); font-size: 13px; }
  .date-count {
    color: var(--hk-muted);
    font-size: 13px;
    font-variant-numeric: tabular-nums;
    text-align: right;
    white-space: nowrap;
  }
  .date-count.soon { color: var(--hk-accent-ink); font-weight: 500; }
  .row-actions { display: flex; gap: 2px; }

  .date-form {
    display: grid;
    grid-template-columns: minmax(0, 0.7fr) minmax(0, 1.3fr) minmax(0, 0.9fr) minmax(0, 1.1fr);
    gap: 14px;
    align-items: end;
  }
  .date-form .name-field { grid-column: span 2; }
  .date-form .kind-field { grid-column: span 2; }
  .date-form .segmented { flex-wrap: nowrap; }
  .date-form .span-all { grid-column: 1 / -1; }
  .form-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .editing {
    padding: 16px;
    margin: 6px -16px;
    border-radius: 14px;
    background: var(--hk-sunken);
    border-top: 0;
  }
  .editing + .date-row { border-top: 0; }
  .add-panel {
    padding: 18px;
    margin-bottom: 6px;
    border-radius: 14px;
    background: var(--hk-sunken);
  }

  .empty {
    display: grid;
    justify-items: start;
    gap: 10px;
    padding: 8px 0 4px;
  }
  .empty strong { font-family: var(--hk-serif); font-weight: 400; font-size: 22px; }
  .empty p { margin: 0; color: var(--hk-muted); max-width: 52ch; }

  /* Pairing */
  .pair {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
    gap: 28px;
  }
  .steps {
    margin: 12px 0 0;
    padding: 0;
    list-style: none;
    counter-reset: step;
    display: grid;
    gap: 10px;
  }
  .steps li {
    counter-increment: step;
    display: grid;
    grid-template-columns: 26px 1fr;
    gap: 10px;
    color: var(--hk-muted);
  }
  .steps li::before {
    content: counter(step);
    display: grid;
    place-items: center;
    width: 24px;
    height: 24px;
    border-radius: 50%;
    border: 1px solid var(--hk-line);
    color: var(--hk-text);
    font-size: 12px;
    font-weight: 600;
  }
  .pair-form { display: grid; gap: 14px; align-content: start; }
  .pair-fields {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 14px;
    align-items: start;
  }
  input.code {
    width: 6.9em;
    min-height: 56px;
    padding: 6px 0 6px 0.45em;
    font-family: var(--hk-serif);
    font-size: 32px;
    letter-spacing: 0.35em;
    font-variant-numeric: lining-nums tabular-nums;
  }
  input.code::placeholder { color: color-mix(in srgb, var(--hk-muted) 55%, transparent); }
  .pair-msg { font-size: 13px; min-height: 20px; margin: 0; }
  .pair-msg.bad { color: var(--hk-error); }
  .pair-msg.good { color: var(--hk-success); }
  .ann-form { display: grid; gap: 14px; }
  .ann-form textarea {
    width: 100%;
    min-height: 64px;
    padding: 8px 12px;
    font: inherit;
    color: var(--hk-text);
    background: var(--hk-surface);
    border: 1px solid var(--hk-line);
    border-radius: var(--hk-radius);
    color-scheme: inherit;
    resize: vertical;
  }
  .ann-form textarea:hover { border-color: color-mix(in srgb, var(--hk-text) 35%, transparent); }
  .ann-form textarea:focus { border-color: var(--hk-accent); outline: none; box-shadow: 0 0 0 3px color-mix(in srgb, var(--hk-accent) 25%, transparent); }
  .ann-count { font-size: 12.5px; color: var(--hk-muted); justify-self: end; }
  .ann-targets { display: grid; gap: 2px; }
  .ann-check { display: flex; align-items: center; gap: 10px; min-height: 36px; cursor: pointer; overflow-wrap: anywhere; min-width: 0; }
  .ann-check input { flex: none; width: 18px; height: 18px; margin: 0; accent-color: var(--hk-accent); }
  .ann-opts { display: flex; flex-wrap: wrap; gap: 14px 24px; align-items: flex-start; }
  .ann-opts .field { flex: 1 1 200px; }
  .ann-error { margin: 0; font-size: 13px; color: var(--hk-error); }
  .ann-error:empty { display: none; }
  .ann-list { display: grid; gap: 10px; margin-top: 18px; }
  .ann-list h3 { margin: 0; }
  .ann-item {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 14px;
    border: 1px solid var(--hk-line);
    border-radius: var(--hk-radius);
    background: var(--hk-sunken);
  }
  .ann-item > div { min-width: 0; display: grid; gap: 4px; }
  .ann-text { margin: 0; overflow-wrap: anywhere; white-space: pre-wrap; }
  .ann-meta { margin: 0; font-size: 12.5px; color: var(--hk-muted); overflow-wrap: anywhere; }
  .ann-item .btn { flex: none; }
  .invite-grid { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 24px; align-items: start; }
  .invite-qr {
    display: grid;
    gap: 8px;
    justify-items: center;
    padding: 12px;
    border-radius: 12px;
    background: #fff;
    color: #000;
  }
  .invite-qr svg { width: 240px; height: 240px; display: block; shape-rendering: crispEdges; }
  .invite-qr .count { font-size: 13px; color: #333; font-variant-numeric: tabular-nums; }
  .invite-qr[hidden] { display: none; }
  .check-row { display: flex; align-items: center; gap: 10px; min-height: 36px; }
  .check-row input { width: 18px; height: 18px; margin: 0; accent-color: var(--hk-accent); }
  .pair-banner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid var(--hk-accent);
    background: color-mix(in srgb, var(--hk-accent) 10%, var(--hk-surface));
  }
  .pair-banner[hidden] { display: none; }
  .pair-banner p { margin: 0; font-weight: 500; }
  .pair-actions { display: flex; flex-wrap: wrap; gap: 8px; }
  .waiting {
    margin-top: 18px;
    padding-top: 14px;
    border-top: 1px solid var(--hk-line);
    display: grid;
    gap: 8px;
  }
  .waiting-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    color: var(--hk-muted);
    font-size: 13px;
  }
  .waiting-head .n { color: var(--hk-text); font-weight: 500; }
  .waiting-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    border-radius: var(--hk-radius);
    background: var(--hk-sunken);
    font-size: 13px;
  }
  .waiting-item .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--hk-accent);
  }
  .waiting-item .age { margin-left: auto; color: var(--hk-muted); font-variant-numeric: tabular-nums; }

  /* Devices */
  .device-head {
    display: grid;
    grid-template-columns: 44px minmax(0, 1fr) auto;
    align-items: center;
    gap: 14px;
  }
  .device-head .btn { position: relative; }
  .btn-label { white-space: nowrap; }
  .device-icon {
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    border-radius: 12px;
    background: var(--hk-sunken);
    color: var(--hk-text);
  }
  .device-icon .icon { width: 22px; height: 22px; }
  .device-title { min-width: 0; display: grid; gap: 2px; }
  .rename {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }
  .rename.rename-open { gap: 8px; }
  .rename.rename-open input.name-input { flex: 1 1 180px; width: auto; min-width: 0; }
  .name-btn {
    min-width: 0;
    padding: 0;
    border: 0;
    background: none;
    color: var(--hk-text);
    font: inherit;
    font-size: 17px;
    font-weight: 600;
    text-align: left;
    overflow-wrap: anywhere;
    cursor: pointer;
  }
  .name-error {
    flex: 1 1 100%;
    color: var(--hk-error);
    font-size: 12.5px;
  }
  .name-error:empty { display: none; }
  .device-meta { color: var(--hk-muted); font-size: 13px; }
  .tag {
    display: inline-block;
    padding: 0 8px;
    margin-right: 6px;
    border-radius: 6px;
    background: var(--hk-sunken);
    color: var(--hk-text);
    font-size: 12px;
    font-weight: 500;
    line-height: 20px;
  }
  .settings {
    margin-top: 18px;
    padding-top: 18px;
    border-top: 1px solid var(--hk-line);
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 18px 28px;
  }
  .settings .wide { grid-column: 1 / -1; }
  .settings > * { min-width: 0; }
  .night {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
    align-items: center;
    gap: 8px;
  }
  .night > * { min-width: 0; }
  .night input { min-width: 0; }
  .night span { color: var(--hk-muted); font-size: 13px; }
  .swatches {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 200px));
    gap: 12px;
    border: 0;
    padding: 0;
    margin: 0;
    min-width: 0;
  }
  .swatches legend { padding: 0; margin-bottom: 6px; font-size: 13px; font-weight: 500; }
  .swatch {
    position: relative;
    display: grid;
    gap: 8px;
    padding: 8px 8px 10px;
    border-radius: 14px;
    border: 1px solid var(--hk-line);
    cursor: pointer;
    min-width: 0;
  }
  .swatch input { position: absolute; opacity: 0; pointer-events: none; }
  .swatch:has(input:checked) { border-color: var(--hk-accent); box-shadow: 0 0 0 1px var(--hk-accent); }
  .swatch .art {
    aspect-ratio: 16 / 9;
    border-radius: 8px;
    position: relative;
  }
  .swatch .art.ATMOSPHERIC { background: linear-gradient(180deg, #1b2a4a 0%, #4a5f8f 48%, #e5a06b 82%, #f3c58a 100%); }
  .swatch .art.AURORA { background: linear-gradient(160deg, #0b1d2a 10%, #136a6a 45%, #5b3f8f 75%, #0b1d2a 100%); }
  .swatch .art.MINIMAL { background: linear-gradient(180deg, #2a2d33 0%, #111317 100%); }
  .swatch .art::after {
    content: "21:40";
    position: absolute;
    left: 10px;
    bottom: 6px;
    color: rgba(255, 255, 255, 0.9);
    font-family: var(--hk-serif);
    font-size: 18px;
  }
  .swatch .check {
    position: absolute;
    top: 14px;
    right: 14px;
    display: none;
    place-items: center;
    width: 22px;
    height: 22px;
    border-radius: 50%;
    background: var(--hk-accent);
    color: var(--hk-on-accent);
  }
  .swatch .check .icon { width: 14px; height: 14px; stroke-width: 2.6; }
  .swatch:has(input:checked) .check { display: grid; }
  .swatch .s-name { font-weight: 600; font-size: 13px; padding: 0 4px; min-width: 0; overflow-wrap: break-word; hyphens: auto; }
  .swatch .s-desc { color: var(--hk-muted); font-size: 12px; padding: 0 4px; line-height: 1.35; }

  /* Festivals */
  .master {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }
  .toolbar {
    display: flex;
    gap: 12px;
    align-items: center;
    flex-wrap: wrap;
    margin-bottom: 4px;
  }
  .search {
    position: relative;
    flex: 1 1 240px;
    max-width: 360px;
  }
  .search .icon {
    position: absolute;
    left: 12px;
    top: 50%;
    transform: translateY(-50%);
    width: 18px;
    height: 18px;
    color: var(--hk-muted);
  }
  .search input { padding-left: 38px; }
  .fest-table { width: 100%; border-collapse: collapse; }
  .fest-table th {
    text-align: left;
    font-weight: 500;
    font-size: 12.5px;
    color: var(--hk-muted);
    padding: 10px 0 8px;
  }
  .fest-table th.col { width: 92px; text-align: center; }
  .fest-table td { padding: 10px 0; border-top: 1px solid var(--hk-line); }
  .fest-table td.col { text-align: center; }
  .fest-table td.col input.switch { vertical-align: middle; }
  .fest-table td { min-width: 0; overflow-wrap: anywhere; }
  .art-cell {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    min-width: 0;
  }
  .art-cell input.switch:disabled { opacity: 0.45; cursor: not-allowed; }
  .art-none, .art-note { color: var(--hk-muted); font-size: 12px; line-height: 1.3; }
  .art-hint {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
    clip-path: inset(50%);
    white-space: nowrap;
    color: var(--hk-muted);
    font-size: 11px;
  }
  .group-title {
    font-family: var(--hk-serif);
    font-size: 19px;
    font-weight: 400;
    color: var(--hk-muted);
    padding-top: 18px !important;
    border-top: 0 !important;
  }

  /* Household */
  .two-col {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 20px;
    align-items: start;
  }
  .diet { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; border: 0; padding: 0; margin: 0; }
  .diet .choice {
    min-height: 40px;
    padding: 0 14px;
    border: 1px solid var(--hk-line);
    border-radius: var(--hk-radius);
    color: var(--hk-text);
    font-size: 14px;
  }
  .diet .choice:has(input:checked) {
    border-color: var(--hk-accent);
    box-shadow: 0 0 0 1px var(--hk-accent);
    background: color-mix(in srgb, var(--hk-accent) 10%, var(--hk-surface));
  }
  .people { display: grid; margin: 6px 0 14px; }
  .person {
    display: grid;
    grid-template-columns: 34px minmax(0, 1fr) auto;
    align-items: center;
    gap: 12px;
    padding: 9px 0;
    border-top: 1px solid var(--hk-line);
    cursor: pointer;
  }
  .person:first-child { border-top: 0; }
  .avatar {
    display: grid;
    place-items: center;
    width: 34px;
    height: 34px;
    border-radius: 50%;
    background: var(--hk-sunken);
    font-size: 12px;
    font-weight: 600;
  }
  .person .pid {
    display: block;
    color: var(--hk-muted);
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .person input[type="checkbox"] { width: 18px; height: 18px; accent-color: var(--hk-accent); }
  .save-bar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
  .save-bar .hint { font-size: 12.5px; }
  .refusals { display: grid; gap: 6px; }
  .refusal { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-top: 1px solid var(--hk-line); }
  .refusal:first-child { border-top: 0; }
  .refusal .n { color: var(--hk-error); font-variant-numeric: tabular-nums; white-space: nowrap; }

  /* Feedback */
  .alert {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    margin: 20px 0 0;
    padding: 12px 14px;
    border-radius: 12px;
    border: 1px solid color-mix(in srgb, var(--hk-error) 45%, transparent);
    background: color-mix(in srgb, var(--hk-error) 8%, var(--hk-surface));
  }
  .alert .icon { color: var(--hk-error); margin-top: 1px; }
  .alert .msg { flex: 1; }
  .alert.info { border-color: var(--hk-line); background: var(--hk-surface); }
  .alert.info .icon { color: var(--hk-muted); }
  .toast-region {
    position: fixed;
    left: 50%;
    bottom: 24px;
    transform: translateX(-50%);
    z-index: 5;
    pointer-events: none;
  }
  .toast {
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 10px 16px;
    border-radius: 12px;
    background: var(--hk-text);
    color: var(--primary-background-color, #fff);
    font-weight: 500;
    box-shadow: 0 6px 24px rgba(0, 0, 0, 0.22);
  }
  .toast .icon { color: var(--hk-accent); }
  .skeleton { display: grid; gap: 14px; margin-top: 28px; }
  .bone { height: 14px; border-radius: 6px; background: var(--hk-sunken); }
  .bone.tall { height: 96px; border-radius: 14px; }
  .error-state {
    margin-top: 28px;
    display: grid;
    justify-items: start;
    gap: 10px;
  }
  .error-state strong { font-family: var(--hk-serif); font-weight: 400; font-size: 26px; }
  .error-state p { margin: 0; color: var(--hk-muted); }

  /* Device details */
  .device-details { margin-top: 14px; border-top: 1px solid var(--hk-line); padding-top: 6px; }
  .device-details summary {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 40px;
    padding: 0 6px;
    margin-left: -6px;
    border-radius: 8px;
    cursor: pointer;
    color: var(--hk-muted);
    font-size: 14px;
    list-style: none;
  }
  .device-details summary::-webkit-details-marker { display: none; }
  .device-details summary:hover { color: var(--hk-text); }
  .device-details summary:focus-visible { outline: 2px solid var(--hk-accent); outline-offset: 2px; }
  .device-details summary .icon { width: 16px; height: 16px; transition: transform 150ms ease; }
  .device-details[open] summary .icon { transform: rotate(90deg); }
  @media (prefers-reduced-motion: reduce) {
    .device-details summary .icon { transition: none; }
  }
  .detail-list {
    display: grid;
    grid-template-columns: max-content minmax(0, 1fr);
    gap: 6px 20px;
    margin: 4px 0 8px;
    font-size: 14px;
  }
  .detail-list dt { color: var(--hk-muted); }
  .detail-list dd { margin: 0; color: var(--hk-text); overflow-wrap: anywhere; }
  .detail-list dd.unreported { color: var(--hk-muted); }

  /* Narrow */
  .menu-btn { display: none; margin: 2px 0 0 -8px; }
  :host([narrow]) .menu-btn { display: inline-grid; }
  @media (max-width: 760px) {
    .page { padding: 16px 16px 56px; }
    h1 { font-size: 30px; }
    .masthead { gap: 10px; }
    .masthead-actions { padding-top: 0; }
    .pair-fields { grid-template-columns: 1fr; }
    .invite-grid { grid-template-columns: 1fr; }
    .upcoming {
      grid-template-columns: none;
      grid-auto-flow: column;
      grid-auto-columns: minmax(160px, 62%);
      overflow-x: auto;
      scroll-snap-type: x mandatory;
      scrollbar-width: none;
    }
    .upcoming .when { scroll-snap-align: start; }
    .upcoming .num b { font-size: 44px; }
    .section { padding: 16px; border-radius: 14px; }
    .date-form { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
    .date-form .name-field, .date-form .kind-field { grid-column: 1 / -1; }
    .date-form .segmented { flex-wrap: wrap; }
    .date-row { grid-template-columns: 44px minmax(0, 1fr) auto; gap: 10px; }
    .date-row .date-count { grid-column: 2; grid-row: 2; text-align: left; margin-top: -8px; }
    .date-row .row-actions { grid-column: 3; grid-row: 1 / span 2; }
    .day b { font-size: 26px; }
    .pair { grid-template-columns: 1fr; gap: 18px; }
    .settings { grid-template-columns: 1fr; }
    .swatches { grid-template-columns: repeat(3, minmax(0, 1fr)); }
    .two-col { grid-template-columns: 1fr; }
    .editing { margin: 6px -10px; padding: 14px 10px; }
    .fest-table th.col { width: 64px; }
    .art-cell { flex-wrap: wrap; justify-content: center; }
    .ann-opts { display: grid; gap: 14px; }
  }
  @media (max-width: 420px) {
    .night { grid-template-columns: minmax(0, 1fr); gap: 6px; }
    .swatches { gap: 8px; }
    .swatch { padding: 6px 6px 8px; gap: 6px; }
    .swatch .s-name { font-size: 12px; padding: 0 2px; }
    .device-head { gap: 10px; }
    .device-head .btn-label {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      clip-path: inset(50%);
    }
    .art-hint {
      position: static;
      width: auto;
      height: auto;
      overflow: visible;
      clip: auto;
      clip-path: none;
      white-space: normal;
      line-height: 1.25;
    }
    .device-head .btn.danger-text { min-width: 38px; padding: 0 8px; }
    .rename.rename-open input.name-input { flex: 1 1 100%; }
    .detail-list { grid-template-columns: minmax(0, 1fr); gap: 0; }
    .detail-list dd { margin-bottom: 8px; }
    .ann-item { flex-direction: column; align-items: stretch; }
    .ann-item .btn { width: 100%; white-space: normal; }
    .ann-form .form-actions .btn { flex: 1 1 100%; }
    .ann-form .segmented { justify-self: stretch; }
    .ann-form .choice { flex: 1 1 auto; justify-content: center; }
  }
`;

const BaseElement = typeof HTMLElement === "undefined" ? class {} : HTMLElement;

class HomeKioskPanel extends BaseElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._narrow = false;
    this._snapshot = null;
    this._users = [];
    this._writerIds = new Set();
    this._writerDraft = null;
    this._tvUserId = null;
    this._rejections = {};
    this._editingDateId = null;
    this._editDraft = null;
    this._detailsOpen = new Set();
    this._renameId = null;
    this._renameDraft = "";
    this._renameError = "";
    this._renameBusy = false;
    this._adding = false;
    this._statusText = "";
    this._statusError = false;
    this._loadError = "";
    this._live = false;
    this._unsub = null;
    this._loading = false;
    this._mounted = false;
    this._tab = "dates";
    this._festQuery = "";
    this._pairCard = null;
    this._pairOpen = false;
    this._pairPending = 0;
    this._pairBanner = null;
    this._pairCode = null;
    this._tabsObserver = null;
    this._pairTimer = null;
    this._pairBusy = false;
    // Invite QR: the secret lives in this object only, in memory, and is wiped on expiry, cancel or leaving.
    this._inviteCard = null;
    this._inviteOpen = false;
    this._invite = null;
    this._inviteTimer = null;
    // Bumped when an invite is cleared, so a create still in flight is dropped.
    this._inviteGen = 0;
    this._toastTimer = null;
    this._annCard = null;
    this._annTimer = null;
    this._annSeq = 0;
    this._annItems = [];
    this._annLoadError = false;
    this._annShown = false;
    this._annScope = "all";
    this._annTargets = new Set();
    this._onVisibility = () => {
      if (document.hidden) this._clearInvite(true);
      this._syncPairPolling();
      this._syncAnnPolling();
    };
    try {
      const saved = globalThis.sessionStorage && sessionStorage.getItem("home-kiosk-tab");
      if (saved && TABS.some(([id]) => id === saved)) this._tab = saved;
    } catch (_err) {
      // Storage can be blocked; the default tab is fine.
    }
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this.toggleAttribute("dark", Boolean(hass && hass.themes && hass.themes.darkMode));
    if (first && this.isConnected) {
      this._bootstrap();
    }
  }

  get hass() {
    return this._hass;
  }

  set narrow(value) {
    this._narrow = Boolean(value);
    this.toggleAttribute("narrow", this._narrow);
  }

  get narrow() {
    return this._narrow;
  }

  connectedCallback() {
    if (!this._mounted) {
      this._mounted = true;
      this._buildShell();
    }
    if (this._hass && !this._snapshot && !this._loading) {
      this._bootstrap();
    }
    document.addEventListener("visibilitychange", this._onVisibility);
    if (typeof ResizeObserver !== "undefined" && this._tabsEl && !this._tabsObserver) {
      this._tabsObserver = new ResizeObserver(() => {
        this._revealSelectedTab();
        this._updateTabFade();
      });
      this._tabsObserver.observe(this._tabsEl);
    }
    this._syncPairPolling();
    this._syncAnnPolling();
  }

  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._onVisibility);
    this._stopPairPolling();
    this._stopAnnPolling();
    this._clearInvite(true);
    if (this._tabsObserver) {
      this._tabsObserver.disconnect();
      this._tabsObserver = null;
    }
    if (this._toastTimer) {
      clearTimeout(this._toastTimer);
      this._toastTimer = null;
    }
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
  }

  /* ---------- Shell, status and loading ---------- */

  _buildShell() {
    const style = el("style");
    style.textContent = STYLE;

    const menuBtn = h("button", {
      type: "button",
      class: "icon-btn menu-btn",
      "aria-label": "Open the sidebar",
      onclick: () => this.dispatchEvent(new CustomEvent("hass-toggle-menu", { bubbles: true, composed: true })),
    }, icon("menu"));

    this._liveChip = h("span", { class: "live", text: "Connecting" });
    const refreshBtn = h("button", {
      type: "button",
      class: "icon-btn bordered",
      "aria-label": "Refresh",
      title: "Refresh",
      onclick: () => this._bootstrap(),
    }, icon("refresh"));

    const masthead = h("header", { class: "masthead" },
      menuBtn,
      h("div", { class: "titles" }, h("h1", { text: "Home Kiosk" })),
      h("div", { class: "masthead-actions" }, this._liveChip, refreshBtn),
    );
    const lede = h("p", { class: "lede", text: "Family dates, festivals and display settings for your Home Kiosk displays." });

    this._banner = h("div", { class: "alert", role: "alert", hidden: true });
    this._upcoming = h("section", { "aria-label": "Coming up" });
    this._tabsEl = h("div", { class: "tabs", role: "tablist", "aria-label": "Home Kiosk sections" });
    this._tabsEl.addEventListener("scroll", () => this._updateTabFade());
    this._tabsWrap = h("div", { class: "tabs-wrap" }, this._tabsEl);
    this._panelEl = h("div", { role: "tabpanel", id: "hk-panel", tabindex: "-1" });
    this._body = h("div", null, this._upcoming, this._tabsWrap, this._panelEl);
    this._stateEl = h("div");

    this._toast = h("div", { class: "toast-region", role: "status", "aria-live": "polite" });

    const page = h("div", { class: "page" }, masthead, lede, this._banner, this._stateEl, this._body);
    this.shadowRoot.replaceChildren(style, page, this._toast);
    this._renderState();
  }

  /** Errors and sticky notices stay until dismissed; other messages show as a toast for a few seconds. */
  _setStatus(text, isError = false, sticky = false) {
    this._statusText = text;
    this._statusError = isError;
    if (!this._banner) return;
    if (this._toastTimer) {
      clearTimeout(this._toastTimer);
      this._toastTimer = null;
    }
    if (!text) {
      this._banner.hidden = true;
      this._banner.replaceChildren();
      this._toast.replaceChildren();
      return;
    }
    if (isError || sticky) {
      this._toast.replaceChildren();
      const dismiss = h("button", {
        type: "button",
        class: "icon-btn",
        "aria-label": "Dismiss",
        onclick: () => this._setStatus(""),
      }, icon("close"));
      this._banner.className = isError ? "alert" : "alert info";
      this._banner.setAttribute("role", isError ? "alert" : "status");
      this._banner.replaceChildren(icon(isError ? "alert" : "refresh"), h("div", { class: "msg", text }), dismiss);
      this._banner.hidden = false;
    } else {
      this._banner.hidden = true;
      this._banner.replaceChildren();
      this._toast.replaceChildren(h("div", { class: "toast" }, icon("check"), text));
      this._toastTimer = setTimeout(() => {
        this._toast.replaceChildren();
        this._toastTimer = null;
      }, TOAST_MS);
    }
  }

  _setLive(on, label) {
    this._live = on;
    if (!this._liveChip) return;
    this._liveChip.className = `live ${on ? "on" : "off"}`;
    this._liveChip.textContent = label || (on ? "Live" : "Not connected");
  }

  _renderState() {
    if (!this._stateEl) return;
    if (this._snapshot) {
      this._stateEl.replaceChildren();
      this._body.hidden = false;
      return;
    }
    this._body.hidden = true;
    if (this._loadError) {
      this._stateEl.replaceChildren(
        h("div", { class: "error-state", role: "alert" },
          h("strong", { text: "Home Kiosk didn't load" }),
          h("p", { text: this._loadError }),
          h("button", { type: "button", class: "btn primary", onclick: () => this._bootstrap() }, icon("refresh"), "Try again"),
        ),
      );
      return;
    }
    this._stateEl.replaceChildren(
      h("div", { class: "skeleton", "aria-busy": "true", "aria-label": "Loading Home Kiosk" },
        h("div", { class: "bone tall" }),
        h("div", { class: "bone", style: "width: 40%" }),
        h("div", { class: "bone tall" }),
        h("div", { class: "bone tall" }),
      ),
    );
  }

  async _send(msg) {
    return this._hass.connection.sendMessagePromise(msg);
  }

  async _bootstrap() {
    if (!this._hass || this._loading) return;
    this._loading = true;
    this._loadError = "";
    if (!this._snapshot) this._renderState();
    try {
      await this._loadAll();
      await this._subscribe();
    } catch (err) {
      const text = err && err.message ? err.message : "Could not load Home Kiosk.";
      this._setLive(false);
      if (this._snapshot) {
        this._setStatus(text, true);
      } else {
        this._loadError = text;
        this._renderState();
      }
    } finally {
      this._loading = false;
    }
  }

  async _loadAll() {
    const [snap, status, writers, users] = await Promise.all([
      this._send({ type: "home_kiosk/snapshot", api_version: API_VERSION }),
      this._send({ type: "home_kiosk/sync_status" }),
      this._send({ type: "home_kiosk/writers" }).catch(() => ({ user_ids: [] })),
      this._send({ type: "config/auth/list" }).catch(() => []),
    ]);
    this._snapshot = snap;
    this._rejections = (status && status.rejections) || {};
    this._writerIds = new Set((writers && writers.user_ids) || []);
    this._tvUserId = (writers && typeof writers.tv_user_id === "string") ? writers.tv_user_id : null;
    this._users = Array.isArray(users) ? users : [];
    this._renderState();
    this._render();
  }

  async _subscribe() {
    if (this._unsub) {
      this._unsub();
      this._unsub = null;
    }
    if (!this._snapshot) return;
    this._unsub = await this._hass.connection.subscribeMessage(
      (event) => {
        if (event && event.ended) {
          this._setLive(false, "Reloaded");
          this._setStatus("Home Kiosk reloaded; click Refresh.", false, true);
          return;
        }
        if (event && event.resync) {
          this._loadAll().catch(() => {});
          return;
        }
        if (event && Array.isArray(event.changes)) {
          this._applyChanges(event.revision, event.changes);
        }
      },
      {
        type: "home_kiosk/subscribe",
        api_version: API_VERSION,
        after_revision: this._snapshot.revision,
        epoch: this._snapshot.epoch,
      },
    );
    this._setLive(true);
  }

  _applyChanges(revision, changes) {
    if (!this._snapshot) return;
    if (revision <= this._snapshot.revision) return;
    this._snapshot.revision = revision;
    for (const c of changes) {
      if (c.type === "family_date" && c.item) {
        const idx = this._snapshot.family_dates.findIndex((d) => d.id === c.item.id);
        if (idx >= 0) this._snapshot.family_dates[idx] = c.item;
        else this._snapshot.family_dates.push(c.item);
      } else if (c.type === "toggle") {
        if (c.scope === "art_all") {
          this._snapshot.toggles.art_all = { on: c.on, updated_at: c.updated_at };
        } else {
          if (!this._snapshot.toggles[c.scope]) this._snapshot.toggles[c.scope] = {};
          this._snapshot.toggles[c.scope][c.id] = { on: c.on, updated_at: c.updated_at };
        }
      } else if (c.type === "diet") {
        this._snapshot.diet = { value: c.value, updated_at: c.updated_at };
      } else if (c.type === "catalogue") {
        this._snapshot.catalogue = c.items || [];
      } else if (c.type === "device" && c.device) {
        const idx = this._snapshot.devices.findIndex((d) => d.device_id === c.device.device_id);
        if (idx >= 0) this._snapshot.devices[idx] = c.device;
        else this._snapshot.devices.push(c.device);
      } else if (c.type === "device_removed") {
        this._snapshot.devices = this._snapshot.devices.filter((d) => d.device_id !== c.device_id);
      }
    }
    this._render();
  }

  async _applyEdits(edits, okMessage) {
    try {
      const res = await this._send({
        type: "home_kiosk/apply",
        api_version: API_VERSION,
        edits,
      });
      if (res && res.rejected && res.rejected.length > 0) {
        this._setStatus(`Refused: ${res.rejected[0].reason}`, true);
        await this._loadAll();
        return false;
      }
      if (okMessage) this._setStatus(okMessage, false);
      return true;
    } catch (err) {
      this._setStatus(err && err.message ? err.message : "Update failed.", true);
      return false;
    }
  }

  /* ---------- Render ---------- */

  _liveDates() {
    return (this._snapshot.family_dates || []).filter((d) => !d.deleted);
  }

  _render() {
    if (!this._snapshot || !this._panelEl) return;
    const focusKey = this._focusKey();
    this._renderUpcoming();
    this._renderTabs();
    let content;
    if (this._tab === "displays") content = this._renderDisplays();
    else if (this._tab === "festivals") content = this._renderFestivals();
    else if (this._tab === "household") content = this._renderHousehold();
    else content = this._renderDates();
    this._panelEl.replaceChildren(content);
    this._panelEl.setAttribute("aria-labelledby", `hk-tab-${this._tab}`);
    this._restoreFocus(focusKey);
    this._syncPairPolling();
    this._syncAnnPolling();
  }

  /**
   * Remember which control had focus, and what was typed in it, so a live update does not drop a
   * keyboard user's place or a half-typed value.
   */
  _focusKey() {
    const active = this.shadowRoot.activeElement;
    if (!active || !active.dataset || !active.dataset.fk) return null;
    const typed = active.tagName === "INPUT" && ["text", "search", "number"].includes(active.type);
    return {
      key: active.dataset.fk,
      value: typed ? active.value : null,
      start: typed && active.type !== "number" ? active.selectionStart : null,
      end: typed && active.type !== "number" ? active.selectionEnd : null,
    };
  }

  _restoreFocus(saved) {
    if (!saved) return;
    const target = this.shadowRoot.querySelector(`[data-fk="${CSS.escape(saved.key)}"]`);
    if (!target) return;
    if (this.shadowRoot.activeElement !== target) target.focus();
    if (saved.value !== null && target.value !== saved.value) {
      target.value = saved.value;
      if (saved.start !== null) target.setSelectionRange(saved.start, saved.end);
      // Let the field's own listeners (rename button, weather note, drafts) see the restored text.
      target.dispatchEvent(new Event("input", { bubbles: true }));
    }
  }

  _setTab(id, focus = false) {
    if (this._tab === id) return;
    if (id !== "displays") this._clearInvite(true);
    this._tab = id;
    try {
      if (globalThis.sessionStorage) sessionStorage.setItem("home-kiosk-tab", id);
    } catch (_err) {
      // Not remembered; fine.
    }
    this._render();
    if (focus) {
      const tab = this.shadowRoot.getElementById(`hk-tab-${id}`);
      if (tab) tab.focus();
    }
    const selected = this.shadowRoot.getElementById(`hk-tab-${id}`);
    if (selected && typeof selected.scrollIntoView === "function") {
      selected.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    this._updateTabFade();
  }

  /** Scroll the tab bar (only the bar, never the page) so the selected tab is in view. */
  _revealSelectedTab() {
    const bar = this._tabsEl;
    const tab = this.shadowRoot && this.shadowRoot.getElementById(`hk-tab-${this._tab}`);
    if (!bar || !tab) return;
    const barBox = bar.getBoundingClientRect();
    const tabBox = tab.getBoundingClientRect();
    if (tabBox.left < barBox.left) bar.scrollLeft -= barBox.left - tabBox.left + 8;
    else if (tabBox.right > barBox.right) bar.scrollLeft += tabBox.right - barBox.right + 8;
  }

  /** Fade the edge of the tab bar that has tabs scrolled out of view. */
  _updateTabFade() {
    const bar = this._tabsEl;
    const wrap = this._tabsWrap;
    if (!bar || !wrap) return;
    const left = Math.abs(bar.scrollLeft);
    const hidden = bar.scrollWidth - bar.clientWidth;
    wrap.classList.toggle("fade-start", left > 1);
    wrap.classList.toggle("fade-end", hidden - left > 1);
  }

  _renderTabs() {
    const counts = {
      dates: this._liveDates().length,
      displays: (this._snapshot.devices || []).length,
    };
    const ids = TABS.map(([id]) => id);
    const tabs = TABS.map(([id, label]) => {
      const selected = this._tab === id;
      return h("button", {
        type: "button",
        class: "tab",
        role: "tab",
        id: `hk-tab-${id}`,
        "aria-selected": selected ? "true" : "false",
        "aria-controls": "hk-panel",
        tabindex: selected ? "0" : "-1",
        dataset: { fk: `tab-${id}` },
        onclick: () => this._setTab(id, true),
        onkeydown: (e) => {
          const i = ids.indexOf(id);
          let next = null;
          if (e.key === "ArrowRight") next = ids[(i + 1) % ids.length];
          else if (e.key === "ArrowLeft") next = ids[(i - 1 + ids.length) % ids.length];
          else if (e.key === "Home") next = ids[0];
          else if (e.key === "End") next = ids[ids.length - 1];
          if (next) {
            e.preventDefault();
            this._setTab(next, true);
          }
        },
      }, label, id in counts ? h("span", { class: "count", text: counts[id] }) : null);
    });
    this._tabsEl.replaceChildren(...tabs);
    this._updateTabFade();
  }

  _renderUpcoming() {
    const today = new Date();
    const next = upcomingDates(this._liveDates(), today);
    this._upcoming.hidden = next.length === 0;
    if (next.length === 0) {
      this._upcoming.replaceChildren();
      return;
    }
    this._upcoming.className = "upcoming";
    this._upcoming.replaceChildren(
      ...next.map(({ date, when, days }) => {
        const milestone = milestoneText(date.kind, date.year, when.getFullYear());
        return h("div", { class: days <= 7 ? "when soon" : "when" },
          h("div", { class: "num" },
            h("b", { text: when.getDate() }),
            h("span", { text: MONTHS[when.getMonth()].slice(0, 3) }),
          ),
          h("div", { class: "who", text: date.name }),
          h("div", { class: "what" },
            h("span", { class: "count", text: countdownText(days) }),
            `, ${milestone ? milestone.charAt(0).toLowerCase() + milestone.slice(1) : kindLabel(date.kind).toLowerCase()}`,
          ),
        );
      }),
    );
  }

  _section(title, hint, ...rest) {
    return h("section", { class: "section" },
      h("div", { class: "section-head" },
        h("div", null, h("h2", { text: title }), hint ? h("p", { class: "hint", text: hint }) : null),
      ),
      ...rest,
    );
  }

  /* ---------- Family dates ---------- */

  _dateFields(prefix, values) {
    const nameIn = h("input", {
      type: "text",
      maxLength: 60,
      required: true,
      value: values.name || "",
      placeholder: "Who or what",
      autocomplete: "off",
      dataset: { fk: `${prefix}-name` },
    });
    const kindGroup = h("fieldset", { class: "segmented", role: "radiogroup", "aria-label": "Kind" });
    for (const [k, label] of DATE_KINDS) {
      kindGroup.appendChild(
        h("label", { class: "choice" },
          h("input", { type: "radio", name: `${prefix}-kind`, value: k, defaultChecked: (values.kind || "birthday") === k, dataset: { fk: `${prefix}-kind-${k}` } }),
          label,
        ),
      );
    }
    const monthSel = options(h("select", { dataset: { fk: `${prefix}-month` } }), MONTHS.map((m, i) => [String(i + 1), m]));
    // Default (not just current) values, so the add form's reset() returns to them.
    const monthOption = monthSel.options[(values.month || 1) - 1] || monthSel.options[0];
    monthOption.defaultSelected = true;
    const dayIn = h("input", { type: "number", min: "1", max: "31", required: true, inputMode: "numeric", value: values.day ? String(values.day) : "", dataset: { fk: `${prefix}-day` } });
    const yearIn = h("input", { type: "number", min: "1900", max: "2100", inputMode: "numeric", placeholder: "Year", value: values.year ? String(values.year) : "", dataset: { fk: `${prefix}-year` } });
    const read = () => ({
      name: nameIn.value.trim(),
      kind: (kindGroup.querySelector("input:checked") || { value: "birthday" }).value,
      month: Number(monthSel.value),
      day: Number(dayIn.value),
      year: yearIn.value.trim() ? Number(yearIn.value) : null,
    });
    const grid = h("div", { class: "date-form" },
      h("label", { class: "field name-field" }, h("span", { class: "label", text: "Name" }), nameIn),
      h("div", { class: "field kind-field" }, h("span", { class: "label", text: "Kind" }), kindGroup),
      h("label", { class: "field" }, h("span", { class: "label", text: "Day" }), dayIn),
      h("label", { class: "field" }, h("span", { class: "label", text: "Month" }), monthSel),
      h("label", { class: "field" }, h("span", { class: "label" }, "Year ", h("span", { class: "opt", text: "(optional)" })), yearIn),
    );
    return { grid, read, nameIn };
  }

  _getAddPanel() {
    if (this._addPanel) return this._addPanel;
    const form = h("form", { class: "add-panel", "aria-label": "Add a family date" });
    const { grid, read, nameIn } = this._dateFields("add", {});
    const actions = h("div", { class: "form-actions span-all" },
      h("button", { type: "submit", class: "btn primary", dataset: { fk: "add-submit" } }, "Add date"),
      h("button", {
        type: "button",
        class: "btn quiet",
        onclick: () => {
          form.reset();
          this._adding = false;
          this._render();
        },
      }, "Cancel"),
    );
    grid.appendChild(actions);
    form.appendChild(grid);
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const dateObj = { id: uuid4(), ...read() };
      if (await this._applyEdits([{ op: "upsert_date", date: dateObj }], "Date added.")) {
        form.reset();
        nameIn.focus();
      }
    });
    this._addPanel = form;
    return form;
  }

  _renderDates() {
    const live = this._liveDates()
      .slice()
      .sort((a, b) => a.month - b.month || a.day - b.day || a.name.localeCompare(b.name));
    const today = new Date();

    const addBtn = h("button", {
      type: "button",
      class: "btn primary",
      dataset: { fk: "add-open" },
      onclick: () => {
        this._adding = true;
        this._render();
        const first = this.shadowRoot.querySelector('[data-fk="add-name"]');
        if (first) first.focus();
      },
    }, icon("plus"), "Add date");

    const section = h("section", { class: "section" });
    section.appendChild(
      h("div", { class: "section-head" },
        h("div", null,
          h("h2", { text: "Family dates" }),
          h("p", { class: "hint", text: "Birthdays and anniversaries repeat every year on the kiosk and in the Home Kiosk calendar." }),
        ),
        this._adding ? null : addBtn,
      ),
    );
    if (this._adding) section.appendChild(this._getAddPanel());

    if (live.length === 0) {
      if (!this._adding) {
        section.appendChild(
          h("div", { class: "empty" },
            h("strong", { text: "No family dates yet" }),
            h("p", { text: "Add the first birthday or anniversary. Give a year and the kiosk shows the age or the number of years too." }),
          ),
        );
      }
      return h("div", { class: "stack" }, section);
    }

    let month = null;
    let list = null;
    for (const d of live) {
      if (d.month !== month) {
        month = d.month;
        section.appendChild(h("h3", { class: "month", text: MONTHS[d.month - 1] || d.month }));
        list = h("div", { class: "date-list" });
        section.appendChild(list);
      }
      list.appendChild(this._editingDateId === d.id ? this._renderDateEdit(d) : this._renderDateRow(d, today));
    }
    return h("div", { class: "stack" }, section);
  }

  _renderDateRow(d, today) {
    const when = nextOccurrence(d.month, d.day, today);
    const days = daysUntil(when, today);
    const milestone = milestoneText(d.kind, d.year, when.getFullYear());
    const meta = [kindLabel(d.kind)];
    if (d.year) meta.push(d.kind === "birthday" ? `born ${d.year}` : `since ${d.year}`);
    return h("div", { class: "date-row" },
      h("div", { class: "day", "aria-hidden": "true" },
        h("b", { text: d.day }),
        h("i", { class: d.kind }),
      ),
      h("div", null,
        h("div", { class: "date-name", text: d.name }),
        h("div", { class: "date-meta" },
          h("span", { class: "sr-only", text: `${d.day} ${MONTHS[d.month - 1]}. ` }),
          meta.join(", "),
        ),
      ),
      h("div", { class: days <= 7 ? "date-count soon" : "date-count" },
        countdownText(days),
        milestone ? h("div", { text: milestone }) : null,
      ),
      h("div", { class: "row-actions" },
        h("button", {
          type: "button",
          class: "icon-btn",
          "aria-label": `Edit ${d.name}`,
          title: "Edit",
          dataset: { fk: `edit-${d.id}` },
          onclick: () => {
            this._editingDateId = d.id;
            this._editDraft = null;
            this._render();
            const first = this.shadowRoot.querySelector(`[data-fk="e-${d.id}-name"]`);
            if (first) first.focus();
          },
        }, icon("edit")),
        h("button", {
          type: "button",
          class: "icon-btn danger",
          "aria-label": `Delete ${d.name}`,
          title: "Delete",
          dataset: { fk: `del-${d.id}` },
          onclick: async () => {
            if (!globalThis.confirm(`Delete "${d.name}"?`)) return;
            await this._applyEdits([{ op: "delete_date", id: d.id }], "Date deleted.");
          },
        }, icon("trash")),
      ),
    );
  }

  _renderDateEdit(d) {
    const values = this._editDraft || d;
    const { grid, read } = this._dateFields(`e-${d.id}`, values);
    const form = h("form", { class: "date-row editing", "aria-label": `Edit ${d.name}` });
    grid.addEventListener("input", () => {
      this._editDraft = read();
    });
    grid.addEventListener("change", () => {
      this._editDraft = read();
    });
    const cancel = () => {
      this._editingDateId = null;
      this._editDraft = null;
      this._render();
      const back = this.shadowRoot.querySelector(`[data-fk="edit-${d.id}"]`);
      if (back) back.focus();
    };
    grid.appendChild(
      h("div", { class: "form-actions span-all" },
        h("button", { type: "submit", class: "btn primary", dataset: { fk: `e-${d.id}-save` } }, "Save"),
        h("button", { type: "button", class: "btn quiet", onclick: cancel }, "Cancel"),
      ),
    );
    form.style.display = "block";
    form.appendChild(grid);
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") cancel();
    });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const ok = await this._applyEdits([
        { op: "upsert_date", date: { id: d.id, ...read() } },
      ], "Date updated.");
      if (ok) {
        this._editingDateId = null;
        this._editDraft = null;
        this._render();
      }
    });
    return form;
  }

  /* ---------- Displays and pairing ---------- */

  _renderDisplays() {
    const devices = this._snapshot.devices || [];
    if (this._renameId && !devices.some((x) => x.device_id === this._renameId)) {
      this._renameId = null;
      this._renameDraft = "";
      this._renameError = "";
    }
    const parts = [this._getPairBanner()];
    const toggle = this._renderPairToggle();
    const inviteToggle = this._renderInviteToggle();
    if (devices.length === 0) {
      parts.push(
        h("section", { class: "section" },
          h("div", { class: "empty" },
            h("strong", { text: "No displays yet" }),
            h("p", { text: "A kiosk shows up here once it connects to Home Assistant. You can also pair a new kiosk with a QR code, or a TV with a code." }),
            h("div", { class: "pair-actions" }, inviteToggle, toggle),
          ),
        ),
      );
    }
    // Displays come first; messages and pairing follow them.
    for (const d of devices) parts.push(this._renderDevice(d));
    this._annShown = devices.length > 0;
    if (this._annShown) parts.push(this._getAnnCard(devices));
    if (devices.length > 0) parts.push(h("div", { class: "pair-actions" }, inviteToggle, toggle));
    if (this._inviteOpen) parts.push(this._getInviteCard());
    // Always built, even while closed, so polling keeps the waiting list and banner current.
    const pairCard = this._getPairCard();
    if (this._pairOpen) parts.push(pairCard);
    this._updatePairBanner();
    return h("div", { class: "stack" }, ...parts);
  }

  /* ---------- Messages on the displays ---------- */

  _syncAnnPolling() {
    const visible = !document.hidden;
    if (this.isConnected && this._hass && this._annShown && this._tab === "displays" && visible) {
      if (!this._annTimer) {
        this._annTimer = setInterval(() => this._refreshAnnouncements(), ANN_POLL_MS);
        this._refreshAnnouncements();
      }
    } else {
      this._stopAnnPolling();
    }
  }

  _stopAnnPolling() {
    if (this._annTimer) {
      clearInterval(this._annTimer);
      this._annTimer = null;
    }
  }

  async _refreshAnnouncements() {
    if (!this._hass || !this._annList) return;
    // Only the newest request may update the list; an older answer arriving late is dropped.
    const seq = ++this._annSeq;
    try {
      const res = await this._send({ type: "home_kiosk/announcements", api_version: API_VERSION });
      if (seq !== this._annSeq) return;
      this._annItems = Array.isArray(res && res.announcements) ? res.announcements : [];
      this._annLoadError = false;
    } catch (_err) {
      if (seq !== this._annSeq) return;
      this._annLoadError = true;
    }
    this._renderAnnList();
  }

  _annDisplayName(id) {
    const d = ((this._snapshot && this._snapshot.devices) || []).find((x) => x.device_id === id);
    return d ? d.name : "Removed display";
  }

  _renderAnnList() {
    if (!this._annList) return;
    const now = new Date();
    const children = [];
    if (this._annItems.length > 0) {
      children.push(h("h3", { text: "Showing now" }));
    }
    for (const a of this._annItems) {
      const targets = a.targets === "all"
        ? "All displays"
        : (Array.isArray(a.targets) ? a.targets : []).map((id) => this._annDisplayName(id)).join(", ");
      const meta = [targets];
      if (a.speak) meta.push("Spoken");
      meta.push(a.expires_at ? `Ends in ${timeLeft(a.expires_at, now)}` : "Until cancelled");
      const dismissed = Array.isArray(a.dismissed_by) ? a.dismissed_by : [];
      const text = String(a.text);
      children.push(
        h("div", { class: "ann-item" },
          h("div", null,
            h("p", { class: "ann-text", text }),
            h("p", { class: "ann-meta", text: meta.join(", ") }),
            dismissed.length > 0
              ? h("p", { class: "ann-meta", text: `Dismissed on: ${dismissed.map((id) => this._annDisplayName(id)).join(", ")}` })
              : null,
          ),
          h("button", {
            type: "button",
            class: "btn quiet",
            "aria-label": `Cancel message: ${text.slice(0, 40)}`,
            dataset: { fk: `ann-cancel-${a.id}` },
            onclick: (e) => this._cancelAnnouncement(a.id, e.currentTarget),
          }, "Cancel"),
        ),
      );
    }
    if (this._annLoadError) children.push(h("p", { class: "hint", text: "Couldn't load messages." }));
    const focusKey = this._focusKey();
    this._annList.replaceChildren(...children);
    this._annList.hidden = children.length === 0;
    this._restoreFocus(focusKey);
  }

  async _cancelAnnouncement(id, button) {
    button.disabled = true;
    try {
      await this._send({ type: "home_kiosk/announcement_cancel", api_version: API_VERSION, announcement_id: id });
    } catch (err) {
      if (!(err && err.code === "not_found")) {
        this._setStatus(err && err.message ? err.message : "Cancelling failed.", true);
      }
    }
    this._refreshAnnouncements();
  }

  _annErrorText(err) {
    const code = err && err.code;
    if (code === "limit_exceeded") return "20 messages are already showing. Cancel one first.";
    if (code === "not_found") return "A chosen display is no longer connected.";
    return err && err.message ? err.message : "Sending failed.";
  }

  _updateAnnTargets(devices) {
    const ids = new Set(devices.map((d) => d.device_id));
    for (const id of [...this._annTargets]) if (!ids.has(id)) this._annTargets.delete(id);
    this._annTargetBox.hidden = this._annScope !== "choose";
    this._annTargetBox.replaceChildren(
      ...devices.map((d) => {
        const cb = h("input", { type: "checkbox", checked: this._annTargets.has(d.device_id), dataset: { fk: `ann-target-${d.device_id}` } });
        cb.addEventListener("change", () => {
          if (cb.checked) this._annTargets.add(d.device_id);
          else this._annTargets.delete(d.device_id);
          this._annError.textContent = "";
        });
        return h("label", { class: "ann-check" }, cb, h("span", { text: d.name }));
      }),
    );
  }

  _getAnnCard(devices) {
    if (!this._annCard) this._buildAnnCard();
    this._updateAnnTargets(devices);
    this._renderAnnList();
    return this._annCard;
  }

  _buildAnnCard() {
    const text = h("textarea", { maxLength: ANN_TEXT_MAX, rows: 2, id: "hk-ann-text", dataset: { fk: "ann-text" } });
    const count = h("span", { class: "ann-count", "aria-hidden": "true", text: `0/${ANN_TEXT_MAX}` });
    const error = h("p", { class: "ann-error", role: "alert" });
    this._annError = error;
    text.addEventListener("input", () => {
      count.textContent = `${text.value.length}/${ANN_TEXT_MAX}`;
      error.textContent = "";
    });

    const scope = h("fieldset", { class: "segmented", role: "radiogroup", "aria-label": "Displays" });
    for (const [val, label] of [["all", "All displays"], ["choose", "Choose displays"]]) {
      const radio = h("input", { type: "radio", name: "hk-ann-scope", value: val, checked: this._annScope === val, dataset: { fk: `ann-scope-${val}` } });
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        this._annScope = val;
        this._annTargetBox.hidden = val !== "choose";
        error.textContent = "";
      });
      scope.appendChild(h("label", { class: "choice" }, radio, label));
    }
    this._annTargetBox = h("div", { class: "ann-targets", hidden: true });

    const duration = h("select", { id: "hk-ann-duration", dataset: { fk: "ann-duration" } },
      ...ANN_DURATIONS.map(([val, label]) => h("option", { value: val, selected: val === "1h", text: label })));
    const speak = h("input", { type: "checkbox", id: "hk-ann-speak", dataset: { fk: "ann-speak" } });
    const sendBtn = h("button", { type: "submit", class: "btn primary", dataset: { fk: "ann-send" } }, "Send");

    const form = h("form", { class: "ann-form", "aria-label": "Send a message", noValidate: true },
      h("div", { class: "field" },
        h("label", { class: "label", for: "hk-ann-text", text: "Message" }),
        text,
        count,
      ),
      h("div", { class: "field" },
        h("span", { class: "label", text: "Displays" }),
        scope,
        this._annTargetBox,
      ),
      h("div", { class: "ann-opts" },
        h("div", { class: "field" },
          h("label", { class: "label", for: "hk-ann-duration", text: "Duration" }),
          duration,
        ),
        h("div", { class: "field" },
          h("label", { class: "ann-check", for: "hk-ann-speak" }, speak, h("span", { text: "Also speak it" })),
          h("span", { class: "note", text: "Displays read it aloud too." }),
        ),
      ),
      error,
      h("div", { class: "form-actions" }, sendBtn),
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = text.value.trim();
      if (!body) {
        error.textContent = "Write a message.";
        text.focus();
        return;
      }
      let targets = "all";
      if (this._annScope === "choose") {
        const devices = (this._snapshot && this._snapshot.devices) || [];
        targets = devices.map((d) => d.device_id).filter((id) => this._annTargets.has(id));
        if (targets.length === 0) {
          error.textContent = "Choose at least one display.";
          return;
        }
      }
      error.textContent = "";
      sendBtn.disabled = true;
      try {
        await this._send({
          type: "home_kiosk/announce",
          api_version: API_VERSION,
          text: body,
          targets,
          speak: speak.checked,
          duration_s: announcementDuration(duration.value, new Date()),
        });
        text.value = "";
        count.textContent = `0/${ANN_TEXT_MAX}`;
        this._setStatus("Message sent.", false);
        this._refreshAnnouncements();
      } catch (err) {
        error.textContent = this._annErrorText(err);
      } finally {
        sendBtn.disabled = false;
      }
    });

    this._annList = h("div", { class: "ann-list", hidden: true });
    this._annCard = h("section", { class: "section", "aria-labelledby": "hk-ann-title" },
      h("div", { class: "section-head" }, h("h2", { id: "hk-ann-title", text: "Send a message" })),
      form,
      this._annList,
    );
  }

  _renderInviteToggle() {
    return h("button", {
      type: "button",
      class: "btn",
      "aria-expanded": this._inviteOpen ? "true" : "false",
      "aria-controls": "hk-invite-card",
      dataset: { fk: "invite-open" },
      onclick: () => {
        if (this._inviteOpen) {
          this._clearInvite(true);
        } else {
          this._inviteOpen = true;
          this._render();
        }
      },
    }, this._inviteOpen ? "Hide kiosk pairing" : "Pair a new kiosk");
  }

  _inviteErrorText(err) {
    const code = err && err.code;
    if (code && INVITE_ERRORS[code]) return INVITE_ERRORS[code];
    return "Could not create the invite.";
  }

  /** Forget the invite secret and the QR. With `cancel`, also close it on the server. */
  _clearInvite(cancel) {
    // An invite is "made" from the moment its create is sent, so a cancel also reaches one still in flight.
    const had = this._invite !== null || this._inviteCreating;
    this._inviteGen += 1;
    this._invite = null;
    if (this._inviteTimer) {
      clearInterval(this._inviteTimer);
      this._inviteTimer = null;
    }
    const wasOpen = this._inviteOpen;
    if (cancel) this._inviteOpen = false;
    if (this._inviteQr) {
      this._inviteQr.replaceChildren();
      this._inviteBox.hidden = true;
    }
    // Only an invite this panel made is cancelled: other admins' invites are left alone.
    if (cancel && had && this._hass) {
      this._send({ type: "home_kiosk/invite_cancel_all" }).catch(() => {
        // Best effort: the invite expires on its own within 5 minutes.
      });
    }
    if (cancel && wasOpen && this._mounted && this._snapshot) this._render();
  }

  _tickInvite() {
    const inv = this._invite;
    if (!inv) return;
    const left = Math.max(0, Math.ceil((inv.endsAt - Date.now()) / 1000));
    if (left <= 0) {
      this._clearInvite(false);
      this._inviteMsg("The invite expired. Create a new one.", "bad");
      this._inviteCreate.disabled = false;
      return;
    }
    const m = Math.floor(left / 60);
    this._inviteCount.textContent = `Valid for ${m}:${String(left % 60).padStart(2, "0")}. Use once.`;
  }

  _inviteMsg(text, kind) {
    this._inviteMessage.textContent = text;
    this._inviteMessage.className = `pair-msg ${kind || ""}`;
  }

  async _showInvite(role, address, tls) {
    const gen = this._inviteGen;
    this._inviteCreating = true;
    let qrcodegen;
    let res;
    try {
      [{ default: qrcodegen }, res] = await Promise.all([
        import("./qrcode.js"),
        this._send({ type: "home_kiosk/invite_create", role }),
      ]);
    } finally {
      this._inviteCreating = false;
    }
    if (gen !== this._inviteGen) {
      // Cancelled or left while the invite was being made: drop the secret, never draw it.
      return;
    }
    const text = invitePayload({ host: address.host, port: address.port, tls, code: res.invite, role: res.role });
    const qr = qrcodegen.QrCode.encodeText(text, qrcodegen.QrCode.Ecc.MEDIUM);
    const border = 2;
    const dim = qr.size + border * 2;
    // Built by the parser from numbers only; the secret is in the path geometry, never in markup text.
    const markup = `<svg viewBox="0 0 ${dim} ${dim}" role="img" aria-label="Invite QR code"><path d="${qrPath(qr, border)}" fill="#000"></path></svg>`;
    const svg = document.importNode(new DOMParser().parseFromString(markup, "text/html").body.firstElementChild, true);
    this._invite = { endsAt: Date.now() + Math.min(Number(res.expires_in) || INVITE_TTL_S, INVITE_TTL_S) * 1000 };
    this._inviteQr.replaceChildren(svg);
    this._inviteBox.hidden = false;
    this._tickInvite();
    if (this._inviteTimer) clearInterval(this._inviteTimer);
    this._inviteTimer = setInterval(() => this._tickInvite(), 1000);
  }

  _getInviteCard() {
    if (this._inviteCard) return this._inviteCard;
    const role = options(h("select", { "aria-label": "Kiosk type", dataset: { fk: "invite-role" } }), INVITE_ROLES, "writer");
    const guess = inviteAddress(globalThis.location || { protocol: "http:", hostname: "", port: "" });
    const addrText = guess.host.includes(":") ? `[${guess.host}]:${guess.port}` : `${guess.host}:${guess.port}`;
    const addr = h("input", { type: "text", value: addrText, autocomplete: "off", spellcheck: false, "aria-label": "Home Assistant address", dataset: { fk: "invite-address" } });
    const tlsBox = h("input", { type: "checkbox", dataset: { fk: "invite-tls" } });
    tlsBox.checked = guess.tls;
    this._inviteMessage = h("p", { class: "pair-msg", role: "status", "aria-live": "polite" });
    this._inviteCreate = h("button", { type: "submit", class: "btn primary", dataset: { fk: "invite-create" } }, "Show QR code");
    const form = h("form", { class: "pair-form", "aria-label": "Pair a new kiosk", noValidate: true },
      h("label", { class: "field" }, h("span", { class: "label", text: "Kiosk type" }), role),
      h("label", { class: "field" },
        h("span", { class: "label", text: "Home Assistant address" }),
        addr,
        h("span", { class: "note", text: "The address the kiosk uses on your home network." }),
      ),
      h("label", { class: "check-row" }, tlsBox, h("span", { text: "Address uses https" })),
      h("div", { class: "form-actions" }, this._inviteCreate),
      this._inviteMessage,
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const parsed = parseInviteHost(addr.value, tlsBox.checked ? 443 : 80);
      if (!parsed) {
        this._inviteMsg("Enter the address as host or host:port.", "bad");
        addr.focus();
        return;
      }
      this._inviteCreate.disabled = true;
      this._inviteMsg("");
      try {
        await this._showInvite(role.value, parsed, tlsBox.checked);
      } catch (err) {
        this._clearInvite(false);
        this._inviteMsg(this._inviteErrorText(err), "bad");
      } finally {
        if (!this._invite) this._inviteCreate.disabled = false;
      }
    });
    this._inviteQr = h("div", { role: "group" });
    this._inviteCount = h("span", { class: "count", "aria-live": "off" });
    const done = h("button", { type: "button", class: "btn quiet", dataset: { fk: "invite-cancel" }, onclick: () => {
      this._clearInvite(true);
    } }, "Cancel invite");
    this._inviteBox = h("div", { class: "invite-qr", hidden: true }, this._inviteQr, this._inviteCount, done);
    this._inviteCard = h("section", { class: "section", id: "hk-invite-card", "aria-labelledby": "hk-invite-title" },
      h("h2", { id: "hk-invite-title", text: "Pair a new kiosk" }),
      h("div", { class: "invite-grid" },
        h("div", null,
          h("ol", { class: "steps" },
            h("li", { text: "Open Home Kiosk on the new device while it is on this network." }),
            h("li", { text: "Choose the Home Assistant QR option and scan this code." }),
            h("li", { text: "The code works once and stops working after 5 minutes." }),
          ),
          form,
        ),
        this._inviteBox,
      ),
    );
    return this._inviteCard;
  }

  _renderPairToggle() {
    return h("button", {
      type: "button",
      class: "btn quiet",
      "aria-expanded": this._pairOpen ? "true" : "false",
      "aria-controls": "hk-pair-card",
      dataset: { fk: "pair-open" },
      onclick: () => {
        if (this._pairOpen) {
          this._pairOpen = false;
          this._render();
        } else {
          this._openPair();
        }
      },
    }, this._pairOpen ? "Hide pairing" : "Pair a TV");
  }

  _openPair() {
    this._pairOpen = true;
    this._render();
    if (this._pairCode) this._pairCode.focus();
  }

  _getPairBanner() {
    if (this._pairBanner) return this._pairBanner;
    this._pairBanner = h("div", { class: "pair-banner", role: "status", hidden: true },
      h("p", { text: "A TV is waiting to be paired." }),
      h("button", { type: "button", class: "btn primary", dataset: { fk: "pair-now" }, onclick: () => this._openPair() }, "Pair now"),
    );
    return this._pairBanner;
  }

  _updatePairBanner() {
    if (this._pairBanner) this._pairBanner.hidden = this._pairOpen || this._pairPending === 0;
  }

  _pairErrorText(err) {
    const code = err && err.code;
    if (code && PAIR_ERRORS[code]) return PAIR_ERRORS[code];
    return err && err.message ? err.message : "Pairing failed.";
  }

  _syncPairPolling() {
    const visible = !document.hidden;
    if (this.isConnected && this._hass && this._pairCard && this._tab === "displays" && visible) {
      if (!this._pairTimer) {
        this._pairTimer = setInterval(() => this._refreshPending(), PAIR_POLL_MS);
        this._refreshPending();
      }
    } else {
      this._stopPairPolling();
    }
  }

  _stopPairPolling() {
    if (this._pairTimer) {
      clearInterval(this._pairTimer);
      this._pairTimer = null;
    }
  }

  async _refreshPending() {
    if (!this._hass || !this._pairList || this._pairBusy) return;
    this._pairBusy = true;
    try {
      const res = await this._send({ type: "home_kiosk/pair_pending" });
      const pending = (res && res.pending) || [];
      this._pairPending = pending.length;
      this._updatePairBanner();
      this._pairCount.replaceChildren(
        pending.length === 0
          ? "No displays are waiting."
          : h("span", { class: "n", text: `${pending.length} display${pending.length === 1 ? " is" : "s are"} waiting.` }),
      );
      this._pairCancel.hidden = pending.length === 0;
      const rows = pending.map((p) =>
        h("div", { class: "waiting-item" },
          h("span", { class: "dot" }),
          h("span", { text: String(p.remote) }),
          h("span", { class: "age", text: `${Number(p.age_s)} s ago` }),
        ));
      this._pairList.replaceChildren(...rows);
    } catch (err) {
      this._pairCount.textContent = this._pairErrorText(err);
      this._pairCancel.hidden = false;
    } finally {
      this._pairBusy = false;
    }
  }

  _getPairCard() {
    if (this._pairCard) return this._pairCard;
    const msg = h("p", { class: "pair-msg", role: "status", "aria-live": "polite" });
    const showMsg = (text, kind) => {
      msg.textContent = text;
      msg.className = `pair-msg ${kind || ""}`;
    };
    const code = h("input", {
      type: "text",
      class: "code",
      maxLength: 6,
      autocomplete: "off",
      placeholder: "000000",
      "aria-label": "6-digit code",
      dataset: { fk: "pair-code" },
    });
    code.setAttribute("inputmode", "numeric");
    code.setAttribute("pattern", "[0-9]{6}");
    code.addEventListener("input", () => {
      const digits = code.value.replace(/\D/g, "").slice(0, 6);
      if (digits !== code.value) code.value = digits;
      if (msg.classList.contains("bad")) showMsg("");
    });
    this._pairCode = code;
    const name = h("input", { type: "text", maxLength: 40, placeholder: "e.g. Living room", "aria-label": "Display name", dataset: { fk: "pair-name" } });
    const pairBtn = h("button", { type: "submit", class: "btn primary", dataset: { fk: "pair-submit" } }, "Pair display");
    // noValidate: the panel's own messages explain a bad code or name, not the browser's bubble.
    const form = h("form", { class: "pair-form", "aria-label": "Pair a TV", noValidate: true },
      h("div", { class: "pair-fields" },
        h("label", { class: "field" }, h("span", { class: "label", text: "Code" }), code),
        h("label", { class: "field" }, h("span", { class: "label", text: "Name" }), name),
      ),
      h("div", { class: "form-actions" }, pairBtn),
      msg,
    );
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const value = code.value.trim();
      const label = name.value.trim();
      if (!/^[0-9]{6}$/.test(value)) {
        showMsg("Enter the 6-digit code shown on the TV.", "bad");
        code.focus();
        return;
      }
      if (label.length < 1) {
        showMsg("Enter a name.", "bad");
        name.focus();
        return;
      }
      if (label.length > 40) {
        showMsg("Give the display a name of 1 to 40 characters.", "bad");
        name.focus();
        return;
      }
      code.value = "";
      pairBtn.disabled = true;
      try {
        const res = await this._send({ type: "home_kiosk/pair_approve", code: value, name: label });
        const paired = (res && res.name) || label;
        showMsg(`Paired ${paired}.`, "good");
        this._setStatus(`Paired ${paired}.`, false);
        name.value = "";
        this._refreshPending();
      } catch (err) {
        showMsg(this._pairErrorText(err), "bad");
        code.focus();
      } finally {
        pairBtn.disabled = false;
      }
    });

    this._pairCount = h("span", { text: "Checking for waiting displays..." });
    this._pairCancel = h("button", {
      type: "button",
      class: "btn quiet",
      hidden: true,
      onclick: async () => {
        try {
          await this._send({ type: "home_kiosk/pair_cancel_all" });
          this._setStatus("All waiting displays cancelled.", false);
          this._refreshPending();
        } catch (err) {
          showMsg(this._pairErrorText(err), "bad");
        }
      },
    }, "Cancel all");
    this._pairList = h("div", { class: "list" });

    const card = h("section", { class: "section", id: "hk-pair-card", "aria-labelledby": "hk-pair-title" },
      h("div", { class: "pair" },
        h("div", null,
          h("h2", { id: "hk-pair-title", text: "Pair a TV" }),
          h("ol", { class: "steps" },
            h("li", { text: "Open Home Kiosk on the TV. It must be on this network." }),
            h("li", { text: "Type the 6-digit code the TV shows." }),
            h("li", { text: "Name the display and pair it. The TV then shows Home." }),
          ),
        ),
        form,
      ),
      h("div", { class: "waiting" },
        h("div", { class: "waiting-head" }, this._pairCount, this._pairCancel),
        this._pairList,
      ),
    );
    this._pairCard = card;
    return card;
  }

  _renderNameView(d) {
    const open = () => {
      this._renameId = d.device_id;
      this._renameDraft = d.name;
      this._renameError = "";
      this._render();
      const input = this.shadowRoot.querySelector(`[data-fk="dev-${d.device_id}-name"]`);
      if (input) {
        input.focus();
        input.select();
      }
    };
    return h("div", { class: "rename" },
      h("button", {
        type: "button",
        class: "name-btn",
        title: "Rename",
        dataset: { fk: `dev-${d.device_id}-name-open` },
        onclick: open,
      }, d.name),
      h("button", {
        type: "button",
        class: "icon-btn",
        "aria-label": `Rename ${d.name}`,
        title: "Rename",
        dataset: { fk: `dev-${d.device_id}-edit` },
        onclick: open,
      }, icon("edit")),
    );
  }

  _renderRenameForm(d) {
    const errId = `rename-err-${d.device_id}`;
    const nameIn = h("input", {
      type: "text",
      class: "name-input",
      maxLength: DISPLAY_NAME_MAX,
      value: this._renameDraft,
      "aria-label": "Display name",
      dataset: { fk: `dev-${d.device_id}-name` },
    });
    const errEl = h("div", { class: "name-error", id: errId, role: "alert" }, this._renameError);
    const saveBtn = h("button", { type: "submit", class: "btn primary", dataset: { fk: `dev-${d.device_id}-name-save` } }, "Save");
    saveBtn.disabled = this._renameBusy;
    const showError = (msg) => {
      this._renameError = msg;
      errEl.textContent = msg;
      if (msg) {
        nameIn.setAttribute("aria-invalid", "true");
        nameIn.setAttribute("aria-describedby", errId);
      } else {
        nameIn.removeAttribute("aria-invalid");
        nameIn.removeAttribute("aria-describedby");
      }
    };
    showError(this._renameError);
    const close = () => {
      this._renameId = null;
      this._renameDraft = "";
      this._renameError = "";
      this._render();
      const back = this.shadowRoot.querySelector(`[data-fk="dev-${d.device_id}-edit"]`);
      if (back) back.focus();
    };
    nameIn.addEventListener("input", () => {
      this._renameDraft = nameIn.value;
    });
    const form = h("form", { class: "rename rename-open", "aria-label": `Rename ${d.name}`, novalidate: true },
      nameIn,
      saveBtn,
      h("button", { type: "button", class: "btn quiet", onclick: close }, "Cancel"),
      errEl,
    );
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close();
      }
    });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (this._renameBusy) return;
      const name = nameIn.value.trim();
      const problem = displayNameError(nameIn.value);
      if (problem) {
        showError(problem);
        nameIn.focus();
        return;
      }
      if (name === d.name) {
        close();
        return;
      }
      this._renameBusy = true;
      saveBtn.disabled = true;
      try {
        await this._send({ type: "home_kiosk/rename_device", device_id: d.device_id, name });
        this._renameBusy = false;
        this._setStatus("Display renamed.", false);
        close();
      } catch (err) {
        this._renameBusy = false;
        saveBtn.disabled = false;
        showError(err && err.message ? err.message : "Rename failed.");
        nameIn.focus();
      }
    });
    return form;
  }

  _renderDevice(d) {
    const settings = d.settings || {};
    const isKiosk = d.kind === "kiosk";
    const rename = this._renameId === d.device_id ? this._renderRenameForm(d) : this._renderNameView(d);

    const seen = d.last_seen ? `seen ${relativeTime(d.last_seen, new Date())}` : "never seen";
    const meta = h("div", { class: "device-meta" },
      h("span", { class: "tag", text: isKiosk ? "Kiosk" : "TV" }),
      shortDeviceId(d.device_id)
        ? [h("span", { title: `Device ID ending ${shortDeviceId(d.device_id)}`, text: `ID ${shortDeviceId(d.device_id)}` }), ", "]
        : "",
      d.app_version ? `app ${d.app_version}, ` : "",
      h("span", { title: d.last_seen ? new Date(d.last_seen).toLocaleString() : "", text: seen }),
    );

    const removeBtn = h("button", {
      type: "button",
      class: "btn danger-text",
      "aria-label": `Remove ${d.name}`,
      dataset: { fk: `dev-${d.device_id}-remove` },
      onclick: async () => {
        if (!globalThis.confirm(`Remove "${d.name}"?`)) return;
        try {
          await this._send({ type: "home_kiosk/remove_device", device_id: d.device_id });
          this._setStatus("Device removed.", false);
        } catch (err) {
          this._setStatus(err && err.message ? err.message : "Remove failed.", true);
        }
      },
    }, icon("trash"), h("span", { class: "btn-label", text: "Remove" }));

    const head = h("div", { class: "device-head" },
      h("div", { class: "device-icon" }, icon(isKiosk ? "tablet" : "tv")),
      h("div", { class: "device-title" }, rename, meta),
      removeBtn,
    );

    const save = (partial) => this._saveDeviceSetting(d.device_id, partial);
    const fk = (k) => ({ fk: `dev-${d.device_id}-${k}` });
    const body = h("div", { class: "settings" });
    const clock = h("fieldset", { class: "segmented", role: "radiogroup", "aria-label": "Clock style" });
    for (const [val, label] of CLOCK_STYLES) {
      const radio = h("input", { type: "radio", name: `clock-${d.device_id}`, value: val, checked: (settings.clock_style || "GLASS") === val, dataset: fk(`clock-${val}`) });
      radio.addEventListener("change", () => {
        if (radio.checked) save({ clock_style: val });
      });
      clock.appendChild(h("label", { class: "choice" }, radio, label));
    }
    const clockField = h("div", { class: "field" }, h("span", { class: "label", text: "Clock" }), clock);
    if (isKiosk) {
      const startIn = h("input", { type: "time", value: settings.night_start || "23:00", "aria-label": "Night starts", dataset: fk("night-start") });
      startIn.addEventListener("change", () => save({ night_start: startIn.value }));
      const endIn = h("input", { type: "time", value: settings.night_end || "06:00", "aria-label": "Night ends", dataset: fk("night-end") });
      endIn.addEventListener("change", () => save({ night_end: endIn.value }));

      const corner = h("fieldset", { class: "segmented", role: "radiogroup", "aria-label": "Mic button corner" });
      for (const [val, label] of MIC_CORNERS) {
        const radio = h("input", { type: "radio", name: `mic-${d.device_id}`, value: val, checked: (settings.mic_corner || "RIGHT") === val, dataset: fk(`mic-${val}`) });
        radio.addEventListener("change", () => {
          if (radio.checked) save({ mic_corner: val });
        });
        corner.appendChild(h("label", { class: "choice" }, radio, label));
      }
      const voice = h("input", { type: "checkbox", class: "switch", role: "switch", checked: Boolean(settings.voice_enabled), dataset: fk("voice") });
      voice.addEventListener("change", () => save({ voice_enabled: voice.checked }));

      body.append(
        h("div", { class: "field" },
          h("span", { class: "label", text: "Night hours" }),
          h("div", { class: "night" }, startIn, h("span", { text: "to" }), endIn),
        ),
        h("div", { class: "field" }, h("span", { class: "label", text: "Mic button" }), corner),
        clockField,
        h("div", { class: "field" },
          h("label", { class: "switch-row" },
            h("span", { class: "label", text: "Voice assistant" }),
            voice,
          ),
        ),
      );
    } else if (d.kind === "tv") {
      const styleGroup = h("fieldset", { class: "swatches wide" }, h("legend", { text: "Background" }));
      for (const [val, label] of BACKGROUND_STYLES) {
        const radio = h("input", { type: "radio", name: `bg-${d.device_id}`, value: val, checked: (settings.background_style || "ATMOSPHERIC") === val, dataset: fk(`bg-${val}`) });
        radio.addEventListener("change", () => {
          if (radio.checked) save({ background_style: val });
        });
        styleGroup.appendChild(
          h("label", { class: "swatch" },
            radio,
            h("span", { class: "art " + val, "aria-hidden": "true" }),
            h("span", { class: "check", "aria-hidden": "true" }, icon("check")),
            h("span", { class: "s-name", text: label }),
          ),
        );
      }
      const listId = `weather-${d.device_id}`;
      const weatherIds = Object.keys((this._hass && this._hass.states) || {}).filter((id) => id.startsWith("weather.")).sort();
      const datalist = h("datalist", { id: listId }, ...weatherIds.map((id) => h("option", { value: id })));
      const weatherIn = h("input", {
        type: "text",
        maxLength: WEATHER_ENTITY_MAX,
        placeholder: "weather.home",
        value: typeof settings.weather_entity === "string" ? settings.weather_entity : "weather.home",
        list: listId,
        spellcheck: "false",
        dataset: fk("weather"),
      });
      weatherIn.setAttribute("list", listId);
      const note = h("span", { class: "note" });
      const checkWeather = () => {
        const v = weatherIn.value.trim();
        if (!v) {
          note.textContent = "Empty: the TV shows no weather.";
          note.className = "note";
        } else if (this._hass && this._hass.states && !this._hass.states[v]) {
          note.textContent = `${v} is not an entity in Home Assistant.`;
          note.className = "note warn";
        } else {
          note.textContent = "The TV shows the weather from this entity.";
          note.className = "note";
        }
      };
      checkWeather();
      weatherIn.addEventListener("input", checkWeather);
      weatherIn.addEventListener("change", () => save({ weather_entity: weatherIn.value.trim() }));
      body.append(
        styleGroup,
        clockField,
        h("label", { class: "field" }, h("span", { class: "label", text: "Weather" }), weatherIn, datalist, note),
      );
    }

    const list = h("dl", { class: "detail-list" });
    for (const [label, value] of deviceDetailRows(d, new Date())) {
      list.append(h("dt", { text: label }), h("dd", { class: value === "Not reported" ? "unreported" : "", text: value }));
    }
    const more = h("details", { class: "device-details", open: this._detailsOpen.has(d.device_id) },
      h("summary", { dataset: fk("details") }, icon("chevron"), "Device details"),
      list,
    );
    more.addEventListener("toggle", () => {
      if (more.open) this._detailsOpen.add(d.device_id);
      else this._detailsOpen.delete(d.device_id);
    });

    return h("section", { class: "section", "aria-label": d.name }, head, body.childElementCount ? body : null, more);
  }

  async _saveDeviceSetting(deviceId, partial) {
    try {
      await this._send({
        type: "home_kiosk/device_settings",
        api_version: API_VERSION,
        device_id: deviceId,
        settings: partial,
      });
      this._setStatus("Device settings updated.", false);
    } catch (err) {
      this._setStatus(err && err.message ? err.message : "Could not update device setting.", true);
      await this._loadAll();
    }
  }

  /* ---------- Festivals ---------- */

  _toggleValue(scope, id, fallback) {
    const toggles = this._snapshot.toggles || {};
    if (scope === "art_all") {
      return toggles.art_all ? Boolean(toggles.art_all.on) : fallback;
    }
    const bucket = toggles[scope] || {};
    return id in bucket ? Boolean(bucket[id].on) : fallback;
  }

  _renderFestivals() {
    const master = h("input", { type: "checkbox", class: "switch", role: "switch", checked: this._toggleValue("art_all", null, true), dataset: { fk: "art-all" } });
    master.addEventListener("change", () => {
      this._applyEdits([{ op: "set_toggle", scope: "art_all", on: master.checked }]);
    });
    const masterCard = h("section", { class: "section" },
      h("label", { class: "master" },
        h("div", null,
          h("h2", { text: "Festival art on Home" }),
          h("p", { class: "hint", text: "On a festival day the kiosk Home screen shows its artwork. Turn this off to hide all festival art." }),
        ),
        master,
      ),
    );

    const catalogue = this._snapshot.catalogue || [];
    const listCard = h("section", { class: "section" },
      h("div", { class: "section-head" },
        h("div", null,
          h("h2", { text: "Festivals and holidays" }),
          h("p", { class: "hint", text: "Choose which ones appear on Home, and which show artwork." }),
        ),
      ),
    );
    if (catalogue.length === 0) {
      listCard.appendChild(
        h("div", { class: "empty" },
          h("strong", { text: "No festivals yet" }),
          h("p", { text: "The kiosk publishes its festival list when it first connects. Open Home Kiosk on the kiosk, then come back." }),
        ),
      );
      return h("div", { class: "stack" }, masterCard, listCard);
    }

    const search = h("input", {
      type: "search",
      placeholder: "Find a festival",
      "aria-label": "Find a festival",
      value: this._festQuery,
      dataset: { fk: "fest-search" },
    });
    const tableWrap = h("div");
    const drawTable = () => {
      const q = this._festQuery.trim().toLowerCase();
      const shown = catalogue.filter((item) => !q || String(item.label_en).toLowerCase().includes(q));
      if (shown.length === 0) {
        tableWrap.replaceChildren(h("p", { class: "hint", text: `Nothing matches "${this._festQuery.trim()}".` }));
        return;
      }
      const table = h("table", { class: "fest-table" },
        h("thead", null, h("tr", null,
          h("th", { scope: "col", text: "Name" }),
          h("th", { scope: "col", class: "col", text: "On Home" }),
          h("th", { scope: "col", class: "col", text: "Art" }),
        )),
      );
      const tbody = h("tbody");
      const kinds = [...new Set(shown.map((i) => i.kind))];
      for (const kind of kinds) {
        if (kinds.length > 1) {
          const title = kind === "festival" ? "Festivals" : kind === "holiday" ? "Holidays" : String(kind);
          tbody.appendChild(h("tr", null, h("th", { scope: "rowgroup", colSpan: 3, class: "group-title", text: title })));
        }
        for (const item of shown.filter((i) => i.kind === kind)) {
          const showCb = h("input", {
            type: "checkbox",
            class: "switch",
            role: "switch",
            "aria-label": `Show ${item.label_en} on Home`,
            checked: this._toggleValue(item.kind, item.id, Boolean(item.default_on)),
            dataset: { fk: `show-${item.id}` },
          });
          showCb.addEventListener("change", () => {
            this._applyEdits([{ op: "set_toggle", scope: item.kind, id: item.id, on: showCb.checked }]);
          });
          const art = artCellState(item, showCb.checked);
          let artCell;
          if (art.mode === "none") {
            artCell = h("span", { class: "art-none", text: "No art" });
          } else {
            const needsHome = art.mode === "needs-home";
            const hintId = `art-hint-${item.id}`;
            const artCb = h("input", {
              type: "checkbox",
              class: "switch",
              role: "switch",
              "aria-label": `Art for ${item.label_en}`,
              checked: this._toggleValue("art", item.id, true),
              disabled: needsHome,
              title: needsHome ? "Turn on 'On Home' first" : null,
              "aria-describedby": needsHome ? hintId : null,
              dataset: { fk: `art-${item.id}` },
            });
            artCb.addEventListener("change", () => {
              this._applyEdits([{ op: "set_toggle", scope: "art", id: item.id, on: artCb.checked }]);
            });
            artCell = h("div", { class: "art-cell" },
              artCb,
              needsHome ? h("span", { class: "art-hint", id: hintId, text: "Turn on 'On Home' first" }) : null,
              art.sparkle ? h("span", { class: "art-note", text: "Simple sparkle" }) : null,
            );
          }
          tbody.appendChild(h("tr", null,
            h("td", { text: item.label_en }),
            h("td", { class: "col" }, showCb),
            h("td", { class: "col" }, artCell),
          ));
        }
      }
      table.appendChild(tbody);
      tableWrap.replaceChildren(table);
    };
    search.addEventListener("input", () => {
      this._festQuery = search.value;
      drawTable();
    });
    drawTable();
    listCard.append(
      h("div", { class: "toolbar" }, h("label", { class: "search" }, icon("search"), search)),
      tableWrap,
    );
    return h("div", { class: "stack" }, masterCard, listCard);
  }

  /* ---------- Household ---------- */

  _renderHousehold() {
    return h("div", { class: "stack" },
      h("div", { class: "two-col" }, this._renderDietCard(), this._renderSyncCard()),
      this._renderWritersCard(),
    );
  }

  _renderDietCard() {
    const current = (this._snapshot.diet && this._snapshot.diet.value) || "not_set";
    const group = h("fieldset", { class: "diet", role: "radiogroup", "aria-label": "Household diet" });
    for (const [val, label] of DIET_LABELS) {
      const radio = h("input", { type: "radio", name: "diet", value: val, checked: current === val, dataset: { fk: `diet-${val}` } });
      radio.addEventListener("change", () => {
        if (radio.checked) this._applyEdits([{ op: "set_diet", value: val }], "Diet updated.");
      });
      group.appendChild(h("label", { class: "choice" }, radio, label));
    }
    return this._section("Diet", "The household's food preference, shared with the kiosk.", group);
  }

  _renderWritersCard() {
    // The Home Kiosk TV user can never be a writer (set_writers refuses it).
    const activeUsers = this._users.filter(
      (u) => u && u.is_active && !u.system_generated && u.id !== this._tvUserId,
    );
    if (!this._writerDraft) {
      this._writerDraft = new Set([...this._writerIds].filter((id) => id !== this._tvUserId));
    }
    const selected = this._writerDraft;
    const saved = new Set([...this._writerIds].filter((id) => id !== this._tvUserId));
    const dirty = () => selected.size !== saved.size || [...selected].some((id) => !saved.has(id));

    const saveBtn = h("button", { type: "button", class: "btn primary", dataset: { fk: "writers-save" } }, "Save writers");
    const state = h("span", { class: "hint" });
    const syncState = () => {
      const changed = dirty();
      saveBtn.disabled = !changed;
      state.textContent = changed ? "Unsaved changes" : "";
    };

    const list = h("div", { class: "people" });
    if (activeUsers.length === 0) {
      list.appendChild(h("p", { class: "hint", text: "No user list returned." }));
    }
    for (const user of activeUsers) {
      const cb = h("input", { type: "checkbox", checked: selected.has(user.id), dataset: { fk: `writer-${user.id}` } });
      cb.addEventListener("change", () => {
        if (cb.checked) selected.add(user.id);
        else selected.delete(user.id);
        syncState();
      });
      list.appendChild(
        h("label", { class: "person" },
          h("span", { class: "avatar", "aria-hidden": "true", text: initials(user.name) }),
          h("span", null, user.name || user.id, h("span", { class: "pid", text: user.id })),
          cb,
        ),
      );
    }
    saveBtn.addEventListener("click", async () => {
      try {
        const res = await this._send({
          type: "home_kiosk/set_writers",
          user_ids: Array.from(selected),
        });
        this._writerIds = new Set((res && res.user_ids) || []);
        this._writerDraft = null;
        this._setStatus("Writers saved.", false);
        this._render();
      } catch (err) {
        this._setStatus(err && err.message ? err.message : "Saving writers failed.", true);
      }
    });
    syncState();
    return this._section(
      "Who can edit",
      "Administrators can always edit. Pick other active users allowed to change shared data.",
      list,
      h("div", { class: "save-bar" }, saveBtn, state),
    );
  }

  _renderSyncCard() {
    const entries = Object.entries(this._rejections || {});
    let body;
    if (entries.length === 0) {
      body = h("p", { class: "hint", text: "No refused edits recorded." });
    } else {
      const userMap = new Map(this._users.map((u) => [u.id, u.name]));
      body = h("div", { class: "refusals" },
        ...entries.map(([uid, count]) =>
          h("div", { class: "refusal" },
            h("span", { text: userMap.get(uid) ? `${userMap.get(uid)} (${uid})` : uid }),
            h("span", { class: "n", text: `${count} refused` }),
          )),
      );
    }
    return this._section("Sync", entries.length ? "Edits refused, per user." : null, body);
  }
}

if (typeof customElements !== "undefined" && !customElements.get("home-kiosk-panel")) {
  customElements.define("home-kiosk-panel", HomeKioskPanel);
}
