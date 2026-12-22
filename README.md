# Home Kiosk for Home Assistant

A custom Home Assistant integration (`home_kiosk`) that owns a household's shared home kiosk data: family dates as an all-day yearly calendar, festival and holiday visibility/art switches, household diet preference, per-display device entities, an admin sidebar panel, and a versioned WebSocket API (`API_VERSION = 1`) for kiosks and TVs.

Requires Home Assistant 2026.10.4 or newer.

## Installation (Home Assistant Marketplace)

1. In Home Assistant (2026.10.4+), open **Settings → Marketplace** → menu (`⋮`) → **Custom repositories**.
2. Add `https://github.com/mevivek/home-kiosk-ha-integration` with category **Integration**.
3. Search for **Home Kiosk**, install it, and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Home Kiosk**.

## Writers and access control

- Create a dedicated non-admin Home Assistant user named `home-kiosk` (recommended) for your wall/counter displays and select it during setup under **Users who may edit**.
- Administrators and listed writers may call `home_kiosk/apply`, `home_kiosk/publish_catalogue`, and the family-date services.
- Every signed-in user may read `snapshot`, `subscribe`, and register a device (`register`), capped at 3 devices per non-writer user. Each registered `device_id` stays bound to the first user that registered it.
- Only administrators may access the **Home Kiosk** sidebar panel or call `rename_device`, `remove_device`, `set_writers`, `writers`, and `sync_status`.

## Entities and sidebar panel

- **Hub device (`Home Kiosk hub`):**
  - `calendar.home_kiosk_family_dates`: all-day yearly family dates.
  - `switch.home_kiosk_festival_art`: master festival art toggle.
  - Dynamic catalogue switches: `switch` per published festival/holiday (`show` and `art`), removed from the registry if dropped from a republished catalogue while preserving stored toggle choices.
  - `select.home_kiosk_diet`: `not_set`, `vegetarian`, `jain`, `eggetarian`, `non_vegetarian`, `vegan`.
- **Per registered display (`Kiosk` or `TV`):**
  - Kiosk: `night_start` & `night_end` (`time`), `mic_corner` (`select`), `voice_enabled` (`switch`), `clock_style` (`select`), `last_seen` (`sensor`).
  - TV: `background_style` (`select`), `clock_style` (`select`), `weather_entity` (`text`), `last_seen` (`sensor`).
  - Kiosk and TV: a `notify` entity named after the display (for example `notify.kitchen_kiosk`) for Home Assistant's **Send a notification message** action.
  - `clock_style` (kiosk and TV): `glass` (default) or `luminous`; synced as `GLASS` or `LUMINOUS`.
  - The Home Assistant device shows the manufacturer and model the display reports (else `Home Kiosk` and `Kiosk`/`TV`), its OS as the hardware version and the app version as the software version.
  - Deleting a registered device in Home Assistant removes it from the integration store.
- **Sidebar panel (`Home Kiosk`, admin-only):**
  - Manage family dates (sorted by month and day, add/edit/delete with confirmation), toggle festival visibility and art, set household diet, inspect/configure/remove displays, rename each display with its **Edit** button (each card shows the last 4 characters of the device ID to tell displays apart), configure writer users, and view per-user sync rejection counts.
  - A **Coming up** strip shows the next four family dates with a countdown. Four tabs: **Family dates**, **Displays** (each kiosk and TV with its settings, and an optional **Pair a TV** action), **Festivals** (festival art needs **On Home**; solemn days show "No art", and items with only a simple sparkle say so) and **Household** (diet, who can edit, refused edits). Works in light and dark themes and on phones.

## WebSocket API (version 1)

Every command except the admin-only ones carries `api_version: 1`. Any other version gets `api_version_mismatch`.

| Command | Fields | Result | Who |
|---|---|---|---|
| `home_kiosk/register` | `device_id` (uuid4), `kind` (`kiosk`/`tv`), `app_version` | `api_version, device_id, name, settings, features` (optional server abilities: `device_details`, `art_kinds`, `announcements`; older servers send none) | any user (non-writers capped at 3 devices) |
| `home_kiosk/snapshot` | optional `device_id` (the caller's own display; any for an admin) | `api_version, epoch, revision, family_dates` (tombstones included), `catalogue, toggles, diet, devices` | any user |
| `home_kiosk/subscribe` | `after_revision`, `epoch`, optional `device_id` | one replay event `{revision, changes}` or `{resync: true}`, then one event per revision | any user; at most 3 per connection |
| `home_kiosk/apply` | `edits` (at most 100) | `revision, rejected` | writers and admins |
| `home_kiosk/publish_catalogue` | `items` (at most 300): `id, kind, label_en, label_hi, default_on`, and optional `art` (`scene`, `sparkle` or `none`; send it only when `features` lists `art_kinds`; an unknown value is dropped) | `revision` | writers and admins |
| `home_kiosk/device_settings` | `device_id, settings` | `revision` | the device's bound user, or an admin |
| `home_kiosk/device_details` | `device_id`, optional `manufacturer`, `model`, `os` (each 1-40 characters), `os_api` (1-1000) | `{}`. Invalid values and unknown fields are dropped, not refused; errors `not_found`, `unauthorized` | the device's bound user, or an admin |
| `home_kiosk/announce` | `text` (1-200 characters), `targets` (`"all"` or device ids), `speak`, `duration_s` (1 s to 30 days, or null until cancelled) | `id`; errors `not_found` (unknown display), `limit_exceeded` (20 active) | writers and admins |
| `home_kiosk/announcement_cancel` | `announcement_id` | `{}` | writers and admins |
| `home_kiosk/announcements` | | `announcements` (active, with `targets` and `dismissed_by`) | writers and admins |
| `home_kiosk/announcement_dismiss` | `device_id, announcement_id` | `{}`; hides it on that display only | the device's bound user, or an admin |
| `home_kiosk/rename_device` | `device_id, name` | `revision` | admin |
| `home_kiosk/remove_device` | `device_id` | `revision` | admin |
| `home_kiosk/set_writers` | `user_ids` | `user_ids` | admin |
| `home_kiosk/writers` | | `user_ids`, `tv_user_id`, `kiosk_user_id` | admin |
| `home_kiosk/sync_status` | | `rejections` (refused edits per user id) | admin |
| `home_kiosk/pair_pending` | | `pending` (`age_s`, `remote` per open pairing; codes are never listed) | admin |
| `home_kiosk/pair_approve` | `code` (6 digits), `name` (1-40 characters) | `device_id, name`; errors `invalid_code`, `too_many_tvs`, `tv_user_not_read_only` (the `Home Kiosk TV` user was given admin rights), `tv_user_inactive` (that user was deactivated), `unauthorized` | admin |
| `home_kiosk/pair_cancel_all` | | (also closes every open invite) | admin |
| `home_kiosk/invite_create` | `role` (`writer` or `read_only`) | `invite` (the one-time secret, shown once), `expires_in` (300), `role`; errors `limit_exceeded`, `unauthorized` | admin |
| `home_kiosk/invite_pending` | | `pending` (`age_s`, `role` per open invite; the secret is never listed) | admin |
| `home_kiosk/invite_cancel_all` | | | admin |

Errors: `api_version_mismatch`, `unauthorized`, `invalid_format`, `not_found`, `limit_exceeded`, and `tv_user_not_allowed` from `set_writers` (the `Home Kiosk TV` user can never be a writer). Error messages are fixed and never repeat what was sent.

With `device_id`, `snapshot` also returns `announcements` (`id, text, speak, created_at, expires_at`, those aimed at that display and not dismissed there) and `subscribe` also sends `{announcements: [...]}` events: the display's full list once after the replay and again whenever it changes. These events carry no revision, and announcements never change the revision or epoch.

When the integration is unloaded or reloaded, every subscription receives `{resync: true, ended: true}` and closes. After `{resync: true}`, take a fresh `snapshot` and pass its `epoch` and `revision` when resubscribing.

## Pair a TV display

The Home Kiosk TV app pairs with a 6-digit code instead of a typed token:

1. On the TV app's setup screen, enter the Home Assistant address (or pick it from the list). The TV asks Home Assistant for a code and shows it.
2. In Home Assistant, open the **Home Kiosk** sidebar panel (admin only), open the **Displays** tab, choose **Pair a TV**, type the code shown on the TV, give the display a name (1-40 characters) and approve.
3. The TV receives a long-lived token once and starts showing Home. The token belongs to a dedicated user named `Home Kiosk TV`, created on first pairing. That user is not an admin and may only sign in from the local network. It is never a writer, so it cannot change Home Kiosk data, but like any non-admin Home Assistant user its token can read entity states and call services.

To cut a TV off, remove the display in the panel's **Displays** tab (or on its device page in Home Assistant): that revokes its token at once. To cut off every TV, deactivate or delete the `Home Kiosk TV` user under **Settings > People > Users**. Removing the integration deletes that user and every TV token with it.

The TV talks to `POST /api/home_kiosk/pair` with JSON (`start`, `poll`, `cancel`):

- LAN only: a request from a non-local address, or one that arrives through Home Assistant Cloud remote access, is refused with `403 not_local`. There is no authentication; the code is the secret.
- Codes are made by Home Assistant (6 random digits), single-use and valid for 300 seconds. An approved token that the TV has not collected expires after 120 seconds.
- At most 3 pairings are open at once; a new `start` from the same `device_id` replaces its open one (`409 too_many_open` otherwise). A pairing is cancelled after 5 wrong codes are typed in the panel.
- Per client IP, per minute: 6 `start`, 40 `poll`, 10 `cancel` requests (`429 rate_limited`).
- A TV with a different `api_version` gets `426 api_version`.
- While the integration is unloaded or reloading, the endpoint answers `404 {"error":"not_loaded"}`.

The panel never lists codes: read the code on the TV. Use **Cancel all** to close every open pairing. The TV's token is long-lived (10 years). It is revoked when the TV pairs again and when you remove the display, either in the panel's **Displays** tab or on the device's page in Home Assistant; a removed TV loses access immediately.

## Pair a new kiosk with a QR code

For a kiosk that must edit shared data (for example the iOS kiosk), no token is typed. In the **Home Kiosk** panel (admin only), open the **Displays** tab, choose **Pair a new kiosk**, pick the kind and the address, and show the QR code. The new kiosk scans it within 5 minutes and receives its own long-lived token once, through the same `POST /api/home_kiosk/pair` endpoint (`action: "redeem"`).

- A **Kiosk** token belongs to a dedicated non-admin user named `Home Kiosk` (local network only), created on first use and added to the writer list. A **Read-only display** token belongs to the `Home Kiosk TV` user, as with TV pairing.
- The invite is random, single use, valid for 5 minutes, held in memory only and never logged. The QR holds the address, a secret and a role hint, never a token.
- Each device has its own revocable token: removing the display revokes it at once. A display that is already registered must be removed before it can be paired with a QR code again.
- Additive: `API_VERSION` stays `1`, and TV pairing and existing kiosks are unchanged.

The QR payload and the redeem request and answers are specified in [docs/invite-pairing.md](docs/invite-pairing.md).

### TV settings

- `background_style` (`select`): `ATMOSPHERIC` (default), `AURORA` or `MINIMAL`.
- `clock_style` (`select`): `GLASS` (default) or `LUMINOUS`. Kiosks have the same setting.
- `weather_entity` (`text`): a `weather.*` entity id such as `weather.home` (the default); leave empty to show no weather line. The TV reads weather only from Home Assistant.

## Family dates calendar and services

The calendar `calendar.home_kiosk_family_dates` shows every family date as an all-day yearly event (`29 February` appears on `28 February` in non-leap years; description is `"Birthday"`, `"Anniversary"`, or empty):

- Events must be all-day, with no repeat or `FREQ=YEARLY`.
- Creating an event sets `kind` from a description starting with `birthday` / `जन्मदिन` or `anniversary` / `सालगिरह`, otherwise `other`; `year` starts empty.
- Editing a date preserves its birth year and `kind` (unless description changes) and keeps a `29 February` date on `29 February` when saving without changing the day in a non-leap year. Note: because the non-leap Calendar UI displays `29 February` on `28 February`, moving a `29 February` date permanently to `28 February` must be done from a leap-year view (or via service / sidebar panel).
- Editing or deleting always applies to the whole date.

Services:

| Service | Fields |
|---|---|
| `home_kiosk.add_family_date` | `name`, `kind` (`birthday`/`anniversary`/`other`), `month`, `day`, optional `year`. Returns `{id}` |
| `home_kiosk.update_family_date` | `id`, any of the fields above, and optional `clear_year: true` |
| `home_kiosk.delete_family_date` | `id` |

### Who may edit

- **The WebSocket API and the three services** enforce the configured `writer_user_ids` option (and admins/automations).
- **Home Assistant's Calendar screen** does not pass the active user context to entity handlers, so any Home Assistant user with access to `calendar.home_kiosk_family_dates` can edit dates from the Calendar UI. Restrict entity visibility for read-only accounts if needed.

## Network exposure

The pairing endpoint (TV codes and invite QR codes) is the only unauthenticated route and answers only local-network clients. Do not expose Home Assistant's `/api/home_kiosk/pair` path to the internet through a reverse proxy or tunnel. Everything else requires a signed-in Home Assistant user.

## Messages to displays

Send a short message to the displays from the **Displays** tab (**Send a message**) or with the `home_kiosk.announce` action in an automation: text (1-200 characters), which displays (all, or chosen ones), how long it shows (up to 30 days, or until cancelled), and whether displays also speak it. Only administrators, users allowed to edit Home Kiosk and automations may send. A display can dismiss a message for itself. At most 20 messages are active at once.

Home Assistant's own **Send a notification message** action (`notify.send_message`) works too: target a display's notify entity (or several, or an area). Each display gets the message for one hour, not spoken; a title is put in front of the message (`Title: message`), and the 200-character limit includes it. The same people may send: administrators, users allowed to edit Home Kiosk, and automations; anyone else is refused. Each target display gets its own message and uses one of the 20 slots, so near the limit a call to several displays can reach some and fail for the rest. For spoken messages or another duration, use `home_kiosk.announce`.

## Privacy

All family dates, catalogue items, toggles, diet settings, and device records stay locally in Home Assistant's `.storage/home_kiosk` store. Logs contain IDs and counts only; message text is never logged by Home Kiosk and diagnostics show only how many messages are active. Home Assistant itself records every action call's data on its event bus, so the recorder may keep the text of `home_kiosk.announce` and `notify.send_message` calls like any other action. Device details are only what a display reports about itself (manufacturer, model, OS and API level); serial numbers, IMEI, MAC and IP addresses are never stored. Diagnostics include those details and app versions, never device ids or names.

## Development

```sh
uv sync
uv run pytest -q
```

Licence: MIT.
