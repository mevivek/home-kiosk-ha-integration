# Home Kiosk panel redesign: design

Approved by the owner on 2026-12-17 from a working prototype and screenshots.

## Intent

The admin panel (`custom_components/home_kiosk/frontend/home-kiosk-panel.js`) worked but read as a
wall of equal cards and raw form controls. The owner asked for "a better design", not a realistic or
animated one: clear hierarchy, good forms and lists, clear states, phone and desktop, HA light and
dark themes, accessible contrast and keyboard use. It should feel like the same product as the kiosk
redesign (serif numerals, marigold accent) while staying a flat, modern HA panel.

## Goals

- Clear hierarchy: serif title, a "Coming up" strip of the next four family dates (the one bold
  element), then four tabs: Family dates, Displays, Festivals, Household.
- Family dates grouped by month (still sorted by month and day), with serif day numbers, a colour
  bar per kind, a countdown ("Today", "Tomorrow", "In N days") and the age or years when a year is
  set. Add and edit open an inline form.
- Displays: "Pair a display" card (3 steps, one large code field, name, waiting list, Cancel all),
  then one card per display. Kiosk: photo interval, night hours, mic corner (segmented), voice
  (switch). TV: background as three preview tiles, weather entity with suggestions from
  `hass.states` and a warning when the entity does not exist.
- Festivals: master art switch, search, table with "On Home" and "Art" switches grouped by kind.
- Household: diet as choices, writers with a Save button enabled only when changed, refused edits.
- States: skeleton while loading, error state with "Try again", empty states that say what to do,
  a "Live" chip, success toasts that fade after 4 s, errors that stay until dismissed.
- Phone: a menu button that opens the HA sidebar (`hass-toggle-menu`), stacked forms, a
  horizontally scrolling "Coming up" strip.

## Non-goals and anti-goals

- No realistic, animated or decorative effects; no shadows on cards.
- No new dependencies, no bundled fonts or assets, no external URLs, no `innerHTML`.
- No change to any WebSocket command, message or payload, nor to panel registration or manifest.

## Constraints

- Colours from HA theme variables; brand accent marigold `#F4A93C` (`--hk-accent`), darkened to
  `#8A5300` when used as text in the light theme. Text on marigold buttons is `#241600`.
- Type: system serif stack (`ui-serif`, Iowan Old Style, Palatino, Georgia) for title and numerals;
  HA's body font for everything else. The OFL fonts from the kiosk redesign are not used.
- Placeholder data only in docs and screenshots.

## Approaches considered

1. Restyle the existing card grid in place: least change, but keeps the flat list of seven equal
   cards and the long page on phones.
2. One long page with an anchor nav: everything visible, but pairing polls whenever the page is open
   and the page stays long on phones.
3. **Chosen:** a header with the "Coming up" strip and four tabs. Short pages, pairing polls only
   while Displays is open, and the strip gives the panel its own character.

## Decisions made by the builder (owner can override)

- Marigold is the main button colour instead of the theme's `--primary-color`.
- Background tiles are flat approximations of each TV style, not captures.
- Small behaviour changes: pairing polls only while the Displays tab is open; focus is kept across
  live updates; a half-typed new date, an open edit and unsaved writer changes survive live updates;
  the last tab is remembered for the browser session; pairing errors show in the pairing card.
- Pure date helpers are exported from the module so they can be tested with Node.
