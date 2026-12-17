# Home Kiosk panel redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the panel's UI with the approved design without changing any WebSocket behaviour.

**Architecture:** One plain ES module, `home-kiosk-panel.js`, as today. Pure date and time helpers
are exported; the element guards `HTMLElement` and `customElements` so Node can import the module
in tests.

**Tech Stack:** Vanilla JS custom element with shadow DOM; pytest; Node (optional, for helper tests).

**Spec:** `docs/superpowers/specs/2026-12-17-panel-redesign-design.md`

## Global Constraints

- Every `home_kiosk/*` and `config/auth/list` message keeps its exact type and fields.
- No `http://`, `https://`, external imports or `innerHTML` in the panel source.
- Strings pinned by `tests/test_panel.py` stay verbatim (pair errors, `Living room TV`, `[0-9]{6}`,
  `inputmode`, `clearInterval`, `writers.tv_user_id`, `u.id !== this._tvUserId`).
- Never commit `uv.lock` (revert it after `uv run`).

## Review Focus

1. 29 February in a non-leap year: countdown targets 28 February (pinned in Task 1 tests).
2. A date earlier today vs. later today: "Today" is 0 days, yesterday's date rolls to next year.
3. A live update while a user is typing a new date or editing one must not wipe the input.
4. Pairing polling must stop when the panel is removed or another tab is shown.
5. Year-end: a January date seen in December counts into the next year.

---

### Task 1: Helpers and their tests

**Files:**
- Modify: `custom_components/home_kiosk/frontend/home-kiosk-panel.js`
- Create: `tests/panel_helpers.mjs`, `tests/test_panel_helpers.py`

**Interfaces:**
- Produces: `nextOccurrence(month, day, today) -> Date`, `daysUntil(target, today) -> number`,
  `countdownText(days) -> string`, `milestoneText(kind, birthYear, occurrenceYear) -> string`,
  `upcomingDates(dates, today, limit=4) -> [{date, when, days}]`, `relativeTime(iso, now) -> string`.

- [ ] Write `tests/panel_helpers.mjs` asserting: 29 Feb seen on 2027-01-10 -> 2027-02-28; 29 Feb seen on
  2028-01-10 -> 2028-02-29; same day -> 0 days and "Today"; 1 -> "Tomorrow"; 12 Jan seen on 17 Dec 2026
  -> 2027-01-12, 26 days; 16 Dec seen on 17 Dec 2026 -> 2027; birthday 2016 in 2027 -> "Turns 11";
  anniversary 1994 in 2026 -> "32 years"; 1 year -> "1 year"; no year or future year -> "";
  `upcomingDates` skips deleted, sorts soonest first, honours limit; `relativeTime` for 30 s, 5 min,
  3 h, 2 days, null.
- [ ] `tests/test_panel_helpers.py` runs it with `node` (skip when Node is missing); run it, see it fail.
- [ ] Add the helpers; run it, see it pass.

### Task 2: The redesigned panel

**Files:** Modify `custom_components/home_kiosk/frontend/home-kiosk-panel.js`; extend `tests/test_panel.py`.

- [ ] Add to `tests/test_panel.py`: every WS type is still in the source
  (`home_kiosk/snapshot, sync_status, writers, subscribe, apply, rename_device, remove_device,
  device_settings, set_writers, pair_pending, pair_approve, pair_cancel_all`, `config/auth/list`);
  each `apply` op is still sent (`upsert_date`, `delete_date`, `set_toggle`, `set_diet`); the phone
  menu event `hass-toggle-menu` exists; the panel never reads `innerHTML`.
- [ ] Replace the UI with the approved prototype (tabs, strip, sections, states).
- [ ] `uv run pytest -q` passes; `git checkout uv.lock`.

### Task 3: Docs, screenshots, PR

- [ ] README: panel bullet describes the tabs; pairing steps name the Displays tab.
- [ ] CHANGELOG: Unreleased entry.
- [ ] Whole-branch review, before/after screenshots, PR.
