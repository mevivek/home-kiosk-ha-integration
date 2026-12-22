# Changelog

## Unreleased

TV animations setting
- TVs have a per-device `animations` setting, a JSON boolean, shared by the panel and the TV: the **Animations** switch in the TV's settings on the Displays tab and the switch on the TV's own setup screen show and change the same value. Off shows a still picture that updates once a minute; on adds movement. It has no default: until a value is stored the key is not sent (the TV reports its own value once, using `if_unset`) and the panel shows Off. No entity.
- New `home_kiosk/device_settings` option `if_unset: true`: a key that already has a stored value is skipped and the result is `{revision, applied}`. The `register` result `features` lists `animations`. Additive, so `API_VERSION` stays `1`.
- Security: a TV can now write only `animations`, and only to its own record. All TVs share one Home Assistant user, so a non-admin caller on a TV device must hold the refresh token minted for that device at pairing; any other key, another TV's record or a non-boolean is refused. Before this, a TV's token could change any setting of any TV through this command. This covers `home_kiosk/device_settings` only: Home Assistant entity services for a TV's existing select and text entities, `device_details` and `announcement_dismiss` still trust the shared TV user and are unchanged. A TV not paired through the pairing code (for example one using a hand-made token) has no such token: it keeps reading and showing the setting but can no longer change it, and its refused write is an ordinary `unauthorized` result that leaves the connection and token as they were.

## 0.4.5

Fixes
- Home Assistant no longer logs a "Detected blocking call to read_text ... inside the event loop" warning for `home_kiosk` at startup. The panel now takes its version (used to refresh the cached panel script) from the manifest Home Assistant already loaded instead of reading the file; it still falls back to `0.1.0`. Nothing else in the integration reads files in the event loop.

## 0.4.4

Panel
- Clock hint: under **Clock** in the Displays tab, a short hint explains Glass (frosted glass that refracts the sky) and Luminous (lit serif text with a soft glow), and says the chosen style shows all day and night, dimmed at night, and that a tap never changes it.
- TV weather is now a picker of the `weather.*` entities in Home Assistant (with **No weather** first) instead of a typed box. If the saved entity is not in Home Assistant the picker keeps it as "(not found)" and suggests the one the kiosk would pick: the only weather entity, else `weather.home`. No WebSocket or storage changes.

Presence sensor setting
- Presence sensor setting: kiosk displays have a per-device `presence_sensor` (a `binary_sensor` entity with device class motion, occupancy or presence, or none), chosen in the panel and synced like `clock_style`. A kiosk that follows it never turns on its camera while the sensor is reachable. Additive, so `API_VERSION` stays `1`.

Compatibility / rollout
- Install this integration version before updating the kiosk app that sends `presence_sensor`: older integrations refuse unknown device-setting keys. The kiosk only sends the key when a sensor is set, so only owners who choose a sensor in the panel are affected; going back to an older integration after choosing a sensor leaves that kiosk's device-settings sync refused until the sensor is cleared.

## 0.4.3

Notify entities
- Each kiosk and TV has a `notify` entity named after it, so Home Assistant's **Send a notification message** action (`notify.send_message`) sends it a Home Kiosk message. The message shows for one hour and is not spoken; a title is put in front (`Title: message`) within the 200-character limit. Sending to several displays makes one message per display. Only administrators, users allowed to edit Home Kiosk and automations may send; others are refused with a fixed message. Message text is never logged.

Compatibility
- No WebSocket or storage changes, so `API_VERSION` stays `1` and no app update is needed. Going back to 0.4.2 leaves the notify entities unavailable until they are removed.

## 0.4.2

Messages to displays
- Messages to displays: send a short message from the **Displays** tab (**Send a message**, below the display cards) or the new `home_kiosk.announce` action. Choose all displays or some, how long it shows (5 minutes, 1 hour, until midnight or until cancelled in the panel; up to 30 days from the action) and whether displays also speak it. Active messages are listed under **Showing now** with which displays dismissed them, and can be cancelled. At most 20 are active.
- New WebSocket commands `home_kiosk/announce`, `home_kiosk/announcement_cancel` and `home_kiosk/announcements` (writers and admins) and `home_kiosk/announcement_dismiss` (the display's own user). `snapshot` and `subscribe` accept an optional `device_id` and then carry that display's announcements; subscribe sends them as `{announcements: [...]}` events without a revision. The register `features` lists `announcements`. Older apps that send no `device_id` see no change, so `API_VERSION` stays `1`.
- Announcements are saved with the rest of the data but never change the revision or epoch. Message text is never logged, and diagnostics show only a count.

Festival art
- Catalogue items may carry an optional `art` kind: `scene` (its own festival art), `sparkle` (a simple sparkle) or `none` (no art, for solemn days such as Muharram). The register result's `features` now includes `art_kinds`, and kiosks send `art` only when it is listed, because 0.4.1 and earlier refuse a catalogue with unknown item keys. An unknown `art` value is dropped and the item is kept. Additive, so `API_VERSION` stays `1`.
- Art is never shown as on for an item with art kind `none`: a client may still turn it on and the choice is stored, but the snapshot, live changes and the item's Home Assistant art switch (now unavailable) report it as off.
- Festivals tab: an item's **Art** switch is disabled until its **On Home** is on, with the hint "Turn on 'On Home' first" (visible text on phones; the stored art choice is kept). Items with no art show "No art" instead of a switch, and sparkle-only items show "Simple sparkle".

Compatibility
- All changes are additive, so `API_VERSION` stays `1`. The register `features` list is now `device_details`, `art_kinds` and `announcements`.
- Going back to 0.4.1 still loads. It does not read saved announcements, so they are lost on its next save, and it passes the catalogue `art` field through unchanged.

## 0.4.1

Displays tab
- Removed the kiosk `photo_interval` setting: the kiosk app no longer shows photos. Its `select` entity is removed from the entity registry on setup, so existing installs lose the stale entity, and the panel's **New photo every** control is gone. Stored values are dropped on load without error. Older kiosk builds that still send `photo_interval` in `home_kiosk/device_settings` are accepted and the key is ignored. TVs still refuse it.
- Displays can be renamed from the panel: each display card has an **Edit** button (or click the name). Enter saves, Esc cancels, and errors show next to the field. The name is 1 to 40 characters. Renaming also renames the Home Assistant device.
- Each display card shows the last 4 characters of its device ID next to the kind, app version and last seen, so two displays with the same name can be told apart.
- The Displays tab no longer assumes a TV: connected displays are listed first, and pairing is an optional **Pair a TV** action that opens the pairing form below the list. A banner at the top says "A TV is waiting to be paired." with a **Pair now** button when one is waiting. The pairing name starts empty (placeholder "e.g. Living room") and the intro text is neutral.
- Phone layout: night hours stack on narrow screens, **Remove** stays in the card header (icon only on very narrow screens), and TV background tiles fit the card. The tab bar scrolls sideways on phones, with a fade at the edge that has hidden tabs, and keeps the selected tab in view.

Device details
- Displays can report facts about themselves with the new `home_kiosk/device_details` command: `manufacturer`, `model`, `os` (1-40 characters each) and `os_api` (1-1000). Only the device's bound user or an admin may send it; others get `unauthorized`, and an unknown device gets `not_found`. Invalid values and unknown fields are dropped, not refused, and the answer is `{}`.
- The `home_kiosk/register` result lists `features` (now `["device_details"]`), so an app sends details only to a server that understands them. Older servers send no `features`.
- Device records in `snapshot` and `subscribe` gain `details` and `registered_at` (null for displays registered before this release).
- The Home Assistant device uses the reported manufacturer and model, shows the OS as its hardware version and keeps the app version as its software version.
- Each display card in the panel has a collapsed **Device details** section: manufacturer, model, OS, app version, the last 4 characters of the device ID, first registered and last seen, with "Not reported" for anything an app did not send.
- Diagnostics list each display's kind, app version and details, never its id or name.

Compatibility
- All changes are additive, so `API_VERSION` stays `1`.
- Loading the store ignores device keys it does not know, so a later release's additions never stop it from loading. Downgrading below 0.4.1 is not supported: 0.4.0 cannot read the new `details` and `registered_at` keys.

## 0.4.0

- Redesigned admin sidebar panel: a **Coming up** strip of the next family dates, tabs for Family dates, Displays, Festivals and Household, inline add and edit, switches and choices instead of raw checkboxes, TV background previews, weather entity suggestions, and clear loading, empty, error and success states. Uses Home Assistant theme colours (light and dark) with the kiosk's marigold accent, and system fonts only.
- On phones the panel has a menu button that opens the Home Assistant sidebar.
- Pairing checks for waiting displays only while the **Displays** tab is open.
- The panel's own redesign changes no WebSocket API, entities or panel registration.
- New per-device setting `clock_style` for kiosks and TVs: `GLASS` (default) or `LUMINOUS`, the clock look on the display. It is a `select` entity on each device (`glass`, `luminous`), is synced in `settings` over `home_kiosk/device_settings`, `home_kiosk/snapshot` and `home_kiosk/subscribe`, and is a **Clock** choice for each display in the panel. Devices stored before this release get `GLASS` on load. Unknown values are refused with `invalid_format`.
- The new setting is additive, so `API_VERSION` stays `1`; apps that do not know `clock_style` keep working.

## 0.3.0

TV display support (the Home Kiosk TV screensaver app):

- TV settings: `background_style` (`select`: `ATMOSPHERIC`, `AURORA`, `MINIMAL`; default `ATMOSPHERIC`) and `weather_entity` (`text`: empty or a `weather.*` entity id; default `weather.home`). The TV `photo_interval` setting is removed.
- TV pairing endpoint `POST /api/home_kiosk/pair` (`start`, `poll`, `cancel`): LAN only, unauthenticated, rate limited per client IP, single-use 6-digit codes valid for 5 minutes, at most 3 open pairings. Requests through Home Assistant Cloud remote access are refused like other non-local ones. The long-lived token is handed to the TV once, for a dedicated `Home Kiosk TV` user: not an admin, local-network sign-in only and never a writer, so it cannot change Home Kiosk data, but like any non-admin Home Assistant user its token can read entity states and call services.
- Admin WebSocket commands `home_kiosk/pair_pending`, `home_kiosk/pair_approve` and `home_kiosk/pair_cancel_all`.
- Pairing approval errors: `invalid_code`, `too_many_tvs`, `tv_user_not_read_only`, `tv_user_inactive`; the endpoint answers `404 not_loaded` while the integration is unloaded.
- The TV token is long-lived (10 years) and is revoked on re-pair or when the display is removed. Deactivating or deleting the `Home Kiosk TV` user cuts off every TV; removing the integration deletes that user and its tokens.
- `home_kiosk/set_writers` refuses the `Home Kiosk TV` user (`tv_user_not_allowed`), `home_kiosk/writers` also returns `tv_user_id`, and the panel's writer list leaves that user out.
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
