# Changelog

## 0.3.0

TV display support (the Home Kiosk TV screensaver app):

- TV settings: `background_style` (`select`: `ATMOSPHERIC`, `AURORA`, `MINIMAL`; default `ATMOSPHERIC`) and `weather_entity` (`text`: empty or a `weather.*` entity id; default `weather.home`). The TV `photo_interval` setting is removed.
- TV pairing endpoint `POST /api/home_kiosk/pair` (`start`, `poll`, `cancel`): LAN only, unauthenticated, rate limited per client IP, single-use 6-digit codes valid for 5 minutes, at most 3 open pairings. The long-lived token is handed to the TV once, for a dedicated read-only `Home Kiosk TV` user.
- Admin WebSocket commands `home_kiosk/pair_pending`, `home_kiosk/pair_approve` and `home_kiosk/pair_cancel_all`.
- Pairing approval errors: `invalid_code`, `too_many_tvs`, `tv_user_not_read_only`, `tv_user_inactive`; the endpoint answers `404 not_loaded` while the integration is unloaded.
- The TV token is long-lived (10 years) and is revoked on re-pair or when the display is removed.
- Network exposure: the pairing endpoint is the only unauthenticated route and is LAN-only; do not expose `/api/home_kiosk/pair` through a reverse proxy or tunnel.
- **Pair a display** section in the admin sidebar panel.
- `API_VERSION` stays `1`.

## 0.2.0

Full code rebrand from **Kitchen Kiosk** (`kitchen_kiosk`) to **Home Kiosk** (`home_kiosk`):

- Renamed integration domain to `home_kiosk`, `.storage/home_kiosk`, WebSocket API commands (`home_kiosk/*`), services (`home_kiosk.*`), entities (`calendar.home_kiosk_family_dates`, `switch.home_kiosk_festival_art`, `select.home_kiosk_diet`), and static/panel paths (`/home_kiosk_static/home-kiosk-panel.js`, **Home Kiosk** sidebar panel with `mdi:tablet-dashboard`).
- Updated default kiosk device name to `Kiosk`, default writer username suggestion to `home-kiosk`, and English/Hindi translations.
- Breaking for `0.1.0` installs: remove the old `kitchen_kiosk` entry and add **Home Kiosk** again after updating.

## 0.1.0

Initial release of the Home Kiosk Home Assistant integration:

- Persistent `.storage/home_kiosk` store with server timestamps, 30-day deletion tombstones, revision change log, and epoch-based resyncs.
- Single-instance UI config flow and live options flow for `writer_user_ids` with English and Hindi translations.
- Versioned WebSocket API (`API_VERSION = 1`) for device registration/heartbeats, full snapshots, live subscriptions, shared edits, catalogue publishing, device settings, and admin controls (`rename_device`, `remove_device`, `set_writers`, `writers`, `sync_status`).
- Family-dates yearly calendar (`calendar.home_kiosk_family_dates`) and `add_family_date` / `update_family_date` / `delete_family_date` services.
- Hub entities (`switch.home_kiosk_festival_art`, `select.home_kiosk_diet`, dynamic catalogue `show`/`art` switches) and per-display HA devices (`Kiosk` and `TV`) with settings entities and live `last_seen` sensors.
- Admin-only **Home Kiosk** sidebar panel (`panel_custom`) built as a dependency-free ES module web component.
