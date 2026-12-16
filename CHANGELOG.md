# Changelog

## 0.1.0

Initial release of the Kitchen Kiosk Home Assistant integration:

- Persistent `.storage/kitchen_kiosk` store with server timestamps, 30-day deletion tombstones, revision change log, and epoch-based resyncs.
- Single-instance UI config flow and live options flow for `writer_user_ids` with English and Hindi translations.
- Versioned WebSocket API (`API_VERSION = 1`) for device registration/heartbeats, full snapshots, live subscriptions, shared edits, catalogue publishing, device settings, and admin controls (`rename_device`, `remove_device`, `set_writers`, `writers`, `sync_status`).
- Family-dates yearly calendar (`calendar.kitchen_kiosk_family_dates`) and `add_family_date` / `update_family_date` / `delete_family_date` services.
- Hub entities (`switch.kitchen_kiosk_festival_art`, `select.kitchen_kiosk_diet`, dynamic catalogue `show`/`art` switches) and per-display HA devices (`Kiosk` and `TV`) with settings entities and live `last_seen` sensors.
- Admin-only **Kitchen Kiosk** sidebar panel (`panel_custom`) built as a dependency-free ES module web component.
