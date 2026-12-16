# Kitchen Kiosk for Home Assistant

A custom Home Assistant integration (`kitchen_kiosk`) that keeps a kitchen kiosk's common data in Home Assistant: family dates as a calendar, festival and holiday switches, a household diet setting, and per-display settings, served to kiosks and TVs over a versioned WebSocket API.

Work in progress. Not ready to install yet: so far it has the shared store, the config flow and the WebSocket API.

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

## Development

The tests use [uv](https://docs.astral.sh/uv/) and `pytest-homeassistant-custom-component`.

```
uv sync
uv run pytest -q
```

Licence: MIT.
