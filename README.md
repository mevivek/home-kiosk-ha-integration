# Kitchen Kiosk for Home Assistant

A custom Home Assistant integration (`kitchen_kiosk`) that keeps a kitchen kiosk's common data in Home Assistant: family dates as a calendar, festival and holiday switches, a household diet setting, and per-display settings, served to kiosks and TVs over a versioned WebSocket API.

Work in progress. Not ready to install yet: so far it has the shared store, the config flow, the WebSocket API and the family-dates calendar with its services.

Requires Home Assistant 2026.10.4 or newer.

## WebSocket API (version 1)

Every command except the admin ones carries `api_version: 1`. Any other version gets `api_version_mismatch`.

| Command | Fields | Result | Who |
|---|---|---|---|
| `kitchen_kiosk/register` | `device_id` (uuid4), `kind` (`kiosk`/`tv`), `app_version` | `api_version, device_id, name, settings` | any user; the id is bound to the first user that registers it. A user who is neither a writer nor an admin may register at most 3 devices |
| `kitchen_kiosk/snapshot` | | `api_version, epoch, revision, family_dates` (tombstones included), `catalogue, toggles, diet, devices` | any user |
| `kitchen_kiosk/subscribe` | `after_revision`, `epoch` | one replay event `{revision, changes}` or `{resync: true}`, then one event per revision | any user; at most 3 per connection |
| `kitchen_kiosk/apply` | `edits` (at most 100) | `revision, rejected` | writers and admins |
| `kitchen_kiosk/publish_catalogue` | `items` (at most 300) | `revision` | writers and admins |
| `kitchen_kiosk/device_settings` | `device_id, settings` | `revision` | the device's bound user, or an admin |
| `kitchen_kiosk/rename_device` | `device_id, name` | `revision` | admin |
| `kitchen_kiosk/remove_device` | `device_id` | `revision` | admin |
| `kitchen_kiosk/set_writers` | `user_ids` | `user_ids` | admin |
| `kitchen_kiosk/sync_status` | | `rejections` (refused edits per user id) | admin |

Errors: `api_version_mismatch`, `unauthorized`, `invalid_format`, `not_found`, `limit_exceeded`. Error messages are fixed and never repeat what was sent.

Refused-edit counts per user live only in the admin-only `sync_status`, never in `snapshot`.

A device's `owner_user_id` (the user it is bound to) appears in `snapshot` and in device change events for admins only.

When the integration is unloaded or reloaded, every subscription gets a last event `{resync: true, ended: true}` and is closed. Subscribe again with your epoch; you will get a resync.

If a device's Home Assistant user is deleted or recreated, an admin must remove the device in the panel. Its settings are then lost, and it registers fresh.

After `{resync: true}`, take a `snapshot` and drop any later event whose `revision` is not above the snapshot's. Pass the snapshot's `epoch` with `after_revision` when you resubscribe. After a Home Assistant restart the epoch changes, so the replay is always a resync.

## Family dates calendar and services

The calendar `calendar.kitchen_kiosk_family_dates` (on the "Kitchen Kiosk hub" device) shows every family date as an all-day event that repeats yearly. 29 February shows on 28 February in years that are not leap years. The event description is "Birthday", "Anniversary" or empty.

In Home Assistant's Calendar screen you can create, edit and delete dates:

- Events must be all-day, with no repeat or "every year". Any other repeat is refused.
- A new event's description decides its kind: starting with "birthday" or "anniversary" (any case, or जन्मदिन / सालगिरह) sets it, anything else is "other". The year of birth is left empty.
- Editing a date keeps its year of birth and kind (unless you change the description), and keeps its day unless you move it; a 29 February date shown on 28 February stays on 29 February.
- Editing or deleting always changes the whole date. The "this event" and "this and future" choices make no difference.

Services (all return a clear error and change nothing when refused):

| Service | Fields |
|---|---|
| `kitchen_kiosk.add_family_date` | `name`, `kind` (`birthday`/`anniversary`/`other`), `month`, `day`, optional `year`. Returns `{id}` |
| `kitchen_kiosk.update_family_date` | `id`, and any of the fields above; omitted fields stay; `clear_year: true` removes the year (do not combine with it and `year`) |
| `kitchen_kiosk.delete_family_date` | `id` |

### Who may edit (read this)

- **The WebSocket API and the three services** are limited to administrators and the users in the "Users who may edit" option, which is read live on every call. A service call with no user (an automation, set up by an administrator) is allowed. Anyone else is refused.
- **Home Assistant's Calendar screen is not limited.** Home Assistant does not tell a calendar which user made an edit, so any Home Assistant user may create, edit or delete family dates there. The writer list does not protect it. A login that is not a writer, such as a TV's, could still edit through the Calendar screen or Home Assistant's own `calendar/event/*` WebSocket commands. Give such logins no access to the calendar entity if that matters to you.

## Development

The tests use [uv](https://docs.astral.sh/uv/) and `pytest-homeassistant-custom-component`.

```
uv sync
uv run pytest -q
```

Licence: MIT.
