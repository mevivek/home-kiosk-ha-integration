# Kitchen Kiosk for Home Assistant

A custom Home Assistant integration (`kitchen_kiosk`) that owns a household's shared kitchen kiosk data: family dates as an all-day yearly calendar, festival and holiday visibility/art switches, household diet preference, per-display device entities, an admin sidebar panel, and a versioned WebSocket API (`API_VERSION = 1`) for kiosks and TVs.

Requires Home Assistant 2026.10.4 or newer.

## Installation (Home Assistant Marketplace)

1. In Home Assistant (2026.10.4+), open the built-in **Marketplace** → menu (`⋮`) → **Custom repositories**.
2. Add `https://github.com/mevivek/kitchen-kiosk-ha-integration` with category **Integration**.
3. Search for **Kitchen Kiosk**, install it, and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Kitchen Kiosk**.

## Writers and access control

- Create a dedicated non-admin Home Assistant user named `kitchen-kiosk` (recommended) for your wall/counter displays and select it during setup under **Users who may edit**.
- Administrators and listed writers may call `kitchen_kiosk/apply`, `kitchen_kiosk/publish_catalogue`, and the family-date services.
- Every signed-in user may read `snapshot`, `subscribe`, and register a device (`register`), capped at 3 devices per non-writer user. Each registered `device_id` stays bound to the first user that registered it.
- Only administrators may access the **Kitchen Kiosk** sidebar panel or call `rename_device`, `remove_device`, `set_writers`, `writers`, and `sync_status`.

## Entities and sidebar panel

- **Hub device (`Kitchen Kiosk hub`):**
  - `calendar.kitchen_kiosk_family_dates`: all-day yearly family dates.
  - `switch.kitchen_kiosk_festival_art`: master festival art toggle.
  - Dynamic catalogue switches: `switch` per published festival/holiday (`show` and `art`), removed from the registry if dropped from a republished catalogue while preserving stored toggle choices.
  - `select.kitchen_kiosk_diet`: `not_set`, `vegetarian`, `jain`, `eggetarian`, `non_vegetarian`, `vegan`.
- **Per registered display (`Kiosk` or `TV`):**
  - Kiosk: `photo_interval` (`select`), `night_start` & `night_end` (`time`), `mic_corner` (`select`), `voice_enabled` (`switch`), `last_seen` (`sensor`).
  - TV: `photo_interval` (`select`), `last_seen` (`sensor`).
  - Deleting a registered device in Home Assistant removes it from the integration store.
- **Sidebar panel (`Kitchen Kiosk`, admin-only):**
  - Manage family dates (sorted by month and day, add/edit/delete with confirmation), toggle festival visibility and art, set household diet, inspect/rename/configure/remove displays, configure writer users, and view per-user sync rejection counts.

## WebSocket API (version 1)

Every command except the admin-only ones carries `api_version: 1`. Any other version gets `api_version_mismatch`.

| Command | Fields | Result | Who |
|---|---|---|---|
| `kitchen_kiosk/register` | `device_id` (uuid4), `kind` (`kiosk`/`tv`), `app_version` | `api_version, device_id, name, settings` | any user (non-writers capped at 3 devices) |
| `kitchen_kiosk/snapshot` | | `api_version, epoch, revision, family_dates` (tombstones included), `catalogue, toggles, diet, devices` | any user |
| `kitchen_kiosk/subscribe` | `after_revision`, `epoch` | one replay event `{revision, changes}` or `{resync: true}`, then one event per revision | any user; at most 3 per connection |
| `kitchen_kiosk/apply` | `edits` (at most 100) | `revision, rejected` | writers and admins |
| `kitchen_kiosk/publish_catalogue` | `items` (at most 300) | `revision` | writers and admins |
| `kitchen_kiosk/device_settings` | `device_id, settings` | `revision` | the device's bound user, or an admin |
| `kitchen_kiosk/rename_device` | `device_id, name` | `revision` | admin |
| `kitchen_kiosk/remove_device` | `device_id` | `revision` | admin |
| `kitchen_kiosk/set_writers` | `user_ids` | `user_ids` | admin |
| `kitchen_kiosk/writers` | | `user_ids` | admin |
| `kitchen_kiosk/sync_status` | | `rejections` (refused edits per user id) | admin |

Errors: `api_version_mismatch`, `unauthorized`, `invalid_format`, `not_found`, `limit_exceeded`. Error messages are fixed and never repeat what was sent.

When the integration is unloaded or reloaded, every subscription receives `{resync: true, ended: true}` and closes. After `{resync: true}`, take a fresh `snapshot` and pass its `epoch` and `revision` when resubscribing.

## Family dates calendar and services

The calendar `calendar.kitchen_kiosk_family_dates` shows every family date as an all-day yearly event (`29 February` appears on `28 February` in non-leap years; description is `"Birthday"`, `"Anniversary"`, or empty):

- Events must be all-day, with no repeat or `FREQ=YEARLY`.
- Creating an event sets `kind` from a description starting with `birthday` / `जन्मदिन` or `anniversary` / `सालगिरह`, otherwise `other`; `year` starts empty.
- Editing a date preserves its birth year and `kind` (unless description changes) and keeps a `29 February` date on `29 February` when saving without changing the day in a non-leap year. Note: because the non-leap Calendar UI displays `29 February` on `28 February`, moving a `29 February` date permanently to `28 February` must be done from a leap-year view (or via service / sidebar panel).
- Editing or deleting always applies to the whole date.

Services:

| Service | Fields |
|---|---|
| `kitchen_kiosk.add_family_date` | `name`, `kind` (`birthday`/`anniversary`/`other`), `month`, `day`, optional `year`. Returns `{id}` |
| `kitchen_kiosk.update_family_date` | `id`, any of the fields above, and optional `clear_year: true` |
| `kitchen_kiosk.delete_family_date` | `id` |

### Who may edit

- **The WebSocket API and the three services** enforce the configured `writer_user_ids` option (and admins/automations).
- **Home Assistant's Calendar screen** does not pass the active user context to entity handlers, so any Home Assistant user with access to `calendar.kitchen_kiosk_family_dates` can edit dates from the Calendar UI. Restrict entity visibility for read-only accounts if needed.

## Privacy

All family dates, catalogue items, toggles, diet settings, and device records stay locally in Home Assistant's `.storage/kitchen_kiosk` store. Logs contain IDs and counts only.

## Development

```sh
uv sync
uv run pytest -q
```

Licence: MIT.
