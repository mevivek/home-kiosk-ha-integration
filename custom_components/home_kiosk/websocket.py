"""The home_kiosk/* WebSocket API used by kiosks, TVs and the sidebar panel.

This is the security boundary for the shared household data:

- Any signed-in user may read (`snapshot`, `subscribe`) and register a device.
- A device id is bound to the first user that registers it. Only that user
  may register it again, change its settings or report its details
  (`device_details`); admins may do the last two for any device.
- The `register` result lists the server's optional `features` (for example
  `device_details`), so an app sends only what the server understands.
- Shared data (`apply`, `publish_catalogue`) is written only by users in the
  entry's `writer_user_ids` option, read live on every call, and by admins.
- `rename_device`, `remove_device`, `set_writers` and `sync_status` are admin only.
- `pair_pending`, `pair_approve` and `pair_cancel_all` (TV pairing) are admin
  only. Pairing codes are never listed, logged or echoed.
- `invite_create`, `invite_pending` and `invite_cancel_all` (invite pairing)
  are admin only. `invite_create` is the only answer that carries an invite;
  it is never listed or logged. `pair_cancel_all` cancels invites too.
- A `register` with the token a redeemed invite gave that device confirms the
  token (else it is revoked after 120 s).
- Announcements (`announce`, `announcement_cancel`, `announcements`) are for
  writers and admins. A display gets its own through `snapshot` and
  `subscribe` with its `device_id`, and `announcement_dismiss` hides one on
  that display only; all three need the device's bound user or an admin.
  Announcement text is never logged.
- A user who is neither a writer nor an admin may register at most 3 devices.
- A device's `owner_user_id` is shown to admins only (snapshot and events).
- At most 3 subscriptions per connection. Unloading the entry ends them all
  with a final `{resync: true, ended: true}` event.

Errors use fixed codes and fixed messages; nothing a client sent is ever
echoed into an error or a log line. For that reason the command schema given
to Home Assistant only matches `type`: Home Assistant's own schema errors
quote the offending value back (and log it), so every other field is checked
here, and any bad field or type is `invalid_format`.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps
import logging
from typing import Any

import probatio
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .announcements import AnnouncementError
from .auth import is_writer
from .const import (
    API_VERSION,
    APP_VERSION_MAX,
    CONF_KIOSK_USER_ID,
    CONF_TV_USER_ID,
    CONF_WRITER_USER_IDS,
    DEVICE_DETAIL_TEXT_KEYS,
    DEVICE_NAME_MAX,
    DOMAIN,
    EPOCH_MAX,
    ERR_DEVICE_EXISTS,
    ERR_API_VERSION_MISMATCH,
    ERR_INVALID_CODE,
    ERR_INVALID_FORMAT,
    ERR_INVALID_INVITE,
    ERR_LIMIT_EXCEEDED,
    ERR_NOT_FOUND,
    ERR_TOO_MANY_TVS,
    ERR_TV_USER_INACTIVE,
    ERR_TV_USER_NOT_ALLOWED,
    ERR_TV_USER_NOT_READ_ONLY,
    ERR_UNAUTHORIZED,
    ERR_UNAVAILABLE,
    MAX_CATALOGUE,
    MAX_DEVICES_PER_NON_WRITER,
    MAX_EDITS_PER_APPLY,
    MAX_SETTINGS_KEYS,
    MAX_SUBSCRIPTIONS_PER_CONNECTION,
    MAX_WRITERS,
    SERVER_FEATURES,
)
from .models import validate_uuid4
from .pairing import DATA_PAIRING, PairingError, PairingManager
from .store import KioskStore, KioskStoreError

_LOGGER = logging.getLogger(__name__)

# entry_id -> {token: (connection, end)} for every open home_kiosk/subscribe.
DATA_SUBSCRIPTIONS = f"{DOMAIN}_subscriptions"

_MESSAGES = {
    ERR_API_VERSION_MISMATCH: f"Unsupported API version; this server speaks {API_VERSION}.",
    ERR_UNAUTHORIZED: "Unauthorized.",
    ERR_INVALID_FORMAT: "Invalid format.",
    ERR_NOT_FOUND: "Not found.",
    ERR_LIMIT_EXCEEDED: "Limit exceeded.",
    ERR_INVALID_CODE: "Invalid code.",
    ERR_TOO_MANY_TVS: "Too many TVs.",
    ERR_TV_USER_NOT_READ_ONLY: "The TV user must not be an admin or a writer.",
    ERR_TV_USER_INACTIVE: "The TV user is disabled.",
    ERR_TV_USER_NOT_ALLOWED: "The TV user cannot be a writer.",
    ERR_INVALID_INVITE: "Invalid invite.",
    ERR_DEVICE_EXISTS: "This display is already known; remove it first.",
    ERR_UNAVAILABLE: "The kiosk user must be active, not an admin, and a writer.",
}

# KioskStoreError codes to API error codes.
_STORE_ERRORS = {
    "unauthorized": ERR_UNAUTHORIZED,
    "device_kind_mismatch": ERR_INVALID_FORMAT,
    "too_many_devices": ERR_LIMIT_EXCEEDED,
    "unknown_device": ERR_NOT_FOUND,
}

# A uuid4 string is 36 characters; a user id is 32 hex characters.
_ID_MAX = 64
_KIND_MAX = 16


class _Refused(Exception):
    """End a command with one of the fixed error codes."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------------- field checks
# Each raises vol.Invalid (-> invalid_format) or _Refused(limit_exceeded). None
# of them walks into a list or dict, so an oversize payload costs nothing here.


def _int_min(minimum: int) -> Callable[[Any], int]:
    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise vol.Invalid("int")
        return value

    return check


def _str_max(max_len: int) -> Callable[[Any], str]:
    def check(value: Any) -> str:
        if not isinstance(value, str) or len(value) > max_len:
            raise vol.Invalid("str")
        return value

    return check


def _optional_str_max(max_len: int) -> Callable[[Any], str | None]:
    inner = _str_max(max_len)

    def check(value: Any) -> str | None:
        return None if value is None else inner(value)

    return check


def _list_max(max_len: int) -> Callable[[Any], list]:
    def check(value: Any) -> list:
        if not isinstance(value, list):
            raise vol.Invalid("list")
        if len(value) > max_len:
            raise _Refused(ERR_LIMIT_EXCEEDED)
        return value

    return check


def _dict_max(max_len: int) -> Callable[[Any], dict]:
    def check(value: Any) -> dict:
        if not isinstance(value, dict) or len(value) > max_len:
            raise vol.Invalid("dict")
        return value

    return check


def _check_api_version(msg: dict[str, Any], required: bool) -> None:
    if "api_version" not in msg:
        if required:
            raise _Refused(ERR_INVALID_FORMAT)
        return
    value = msg["api_version"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refused(ERR_INVALID_FORMAT)
    if value != API_VERSION:
        raise _Refused(ERR_API_VERSION_MISMATCH)


def _loaded(hass: HomeAssistant) -> tuple[ConfigEntry, KioskStore]:
    stores = hass.data.get(DOMAIN, {})
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (store := stores.get(entry.entry_id)) is not None:
            return entry, store
    raise _Refused(ERR_NOT_FOUND)


def _is_admin(connection: websocket_api.ActiveConnection) -> bool:
    return connection.user is not None and connection.user.is_admin


def _device_view(device: dict[str, Any], admin: bool) -> dict[str, Any]:
    """A device dict as a caller may see it: the binding is for admins only."""
    if admin:
        return device
    return {k: v for k, v in device.items() if k != "owner_user_id"}


def _changes_view(changes: list[dict[str, Any]], admin: bool) -> list[dict[str, Any]]:
    if admin:
        return changes
    return [
        {**c, "device": _device_view(c["device"], False)} if "device" in c else c
        for c in changes
    ]


def _is_writer(connection: websocket_api.ActiveConnection, entry: ConfigEntry) -> bool:
    return is_writer(entry, connection.user)


def _own_device(connection: websocket_api.ActiveConnection, store: KioskStore, raw_id: Any) -> str:
    """A registered device id the caller acts for: its bound user, or an admin."""
    device_id = validate_uuid4(raw_id)
    device = store.get_device(device_id)
    if device is None:
        raise _Refused(ERR_NOT_FOUND)
    user = connection.user
    if not user.is_admin and (device.owner_user_id is None or device.owner_user_id != user.id):
        raise _Refused(ERR_UNAUTHORIZED)
    return device_id


_ANNOUNCEMENT_ERRORS = {
    "unknown_device": ERR_NOT_FOUND,
    "not_found": ERR_NOT_FOUND,
    "too_many_announcements": ERR_LIMIT_EXCEEDED,
}


def _announcement_refused(err: AnnouncementError) -> _Refused:
    return _Refused(_ANNOUNCEMENT_ERRORS.get(err.code, ERR_INVALID_FORMAT))


type _Handler = Callable[
    [HomeAssistant, websocket_api.ActiveConnection, int, dict[str, Any], ConfigEntry, KioskStore],
    Awaitable[None],
]


def _command(
    command: str,
    fields: dict[Any, Any],
    *,
    admin: bool = False,
    writer: bool = False,
    api_version_required: bool = True,
    drop_unknown_fields: bool = False,
) -> Callable[[_Handler], websocket_api.const.WebSocketCommandHandler]:
    """Register a command whose fields are checked here, not by Home Assistant.

    Order: admin (by Home Assistant), API version, store loaded, writer,
    then the fields. A caller without the right gets `unauthorized` before
    any field is looked at. Unknown fields are refused, unless
    `drop_unknown_fields` (for app-reported facts newer apps may extend).
    """
    schema = vol.Schema(
        {vol.Optional("api_version"): object, **fields},
        extra=vol.REMOVE_EXTRA if drop_unknown_fields else vol.PREVENT_EXTRA,
    )
    outer = probatio.All(
        probatio.Schema({probatio.Required("type"): command}, extra=probatio.ALLOW_EXTRA)
    )

    def decorate(func: _Handler) -> websocket_api.const.WebSocketCommandHandler:
        @wraps(func)
        async def handler(
            hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
        ) -> None:
            msg_id = msg["id"]
            try:
                _check_api_version(msg, api_version_required)
                entry, store = _loaded(hass)
                if writer and not _is_writer(connection, entry):
                    raise _Refused(ERR_UNAUTHORIZED)
                body = {k: v for k, v in msg.items() if k not in ("id", "type")}
                try:
                    data = schema(body)
                except vol.Invalid:
                    raise _Refused(ERR_INVALID_FORMAT) from None
                await func(hass, connection, msg_id, data, entry, store)
            except _Refused as err:
                _LOGGER.debug("Refused %s: %s", command, err.code)
                connection.send_error(msg_id, err.code, _MESSAGES[err.code])
            except vol.Invalid:
                # From the store's validation; its message is a short code, never sent.
                _LOGGER.debug("Refused %s: %s", command, ERR_INVALID_FORMAT)
                connection.send_error(msg_id, ERR_INVALID_FORMAT, _MESSAGES[ERR_INVALID_FORMAT])
            except KioskStoreError as err:
                code = _STORE_ERRORS.get(err.code, ERR_INVALID_FORMAT)
                _LOGGER.debug("Refused %s: %s", command, code)
                connection.send_error(msg_id, code, _MESSAGES[code])

        wrapped = websocket_api.async_response(handler)
        if admin:
            wrapped = websocket_api.require_admin(wrapped)
        return websocket_api.websocket_command(outer)(wrapped)

    return decorate


# ---------------------------------------------------------------------- devices


@_command(
    "home_kiosk/register",
    {
        vol.Required("device_id"): _str_max(_ID_MAX),
        vol.Required("kind"): _str_max(_KIND_MAX),
        vol.Optional("app_version", default=None): _optional_str_max(APP_VERSION_MAX),
    },
)
async def ws_register(hass, connection, msg_id, data, entry, store) -> None:
    """Register a kiosk or TV (or heartbeat). The id is bound to the first user."""
    user = connection.user
    if store.get_device(data["device_id"]) is None and not _is_writer(connection, entry):
        owned = sum(1 for d in store.devices if d.owner_user_id == user.id)
        if owned >= MAX_DEVICES_PER_NON_WRITER:
            raise _Refused(ERR_LIMIT_EXCEEDED)
    device = await store.async_register(
        data["device_id"], data["kind"], data["app_version"], user_id=connection.user.id
    )
    if (manager := hass.data.get(DATA_PAIRING, {}).get(entry.entry_id)) is not None:
        # Keeps the token a redeemed invite gave this device, if this is it.
        manager.confirm(device.device_id, connection.user.id, connection.refresh_token_id)
    connection.send_result(
        msg_id,
        {
            "api_version": API_VERSION,
            "device_id": device.device_id,
            "name": device.name,
            "settings": dict(device.settings),
            "features": list(SERVER_FEATURES),
        },
    )


@_command(
    "home_kiosk/device_settings",
    {
        vol.Required("device_id"): _str_max(_ID_MAX),
        vol.Required("settings"): _dict_max(MAX_SETTINGS_KEYS),
    },
)
async def ws_device_settings(hass, connection, msg_id, data, entry, store) -> None:
    """Change a device's own settings: its bound user, or an admin."""
    device_id = validate_uuid4(data["device_id"])
    device = store.get_device(device_id)
    if device is None:
        raise _Refused(ERR_NOT_FOUND)
    user = connection.user
    if not user.is_admin and (device.owner_user_id is None or device.owner_user_id != user.id):
        raise _Refused(ERR_UNAUTHORIZED)
    revision = await store.async_set_device_settings(device_id, data["settings"])
    connection.send_result(msg_id, {"revision": revision})


@_command(
    "home_kiosk/device_details",
    {
        vol.Required("device_id"): _str_max(_ID_MAX),
        # Checked and cleaned in the store: a bad value is dropped, not refused.
        **{vol.Optional(key): object for key in (*DEVICE_DETAIL_TEXT_KEYS, "os_api")},
    },
    drop_unknown_fields=True,
)
async def ws_device_details(hass, connection, msg_id, data, entry, store) -> None:
    """Record what a display reports about itself: its bound user, or an admin."""
    device_id = validate_uuid4(data["device_id"])
    device = store.get_device(device_id)
    if device is None:
        raise _Refused(ERR_NOT_FOUND)
    user = connection.user
    if not user.is_admin and (device.owner_user_id is None or device.owner_user_id != user.id):
        raise _Refused(ERR_UNAUTHORIZED)
    details = {key: value for key, value in data.items() if key != "device_id"}
    await store.async_set_device_details(device_id, details)
    connection.send_result(msg_id, {})


@_command(
    "home_kiosk/announcement_dismiss",
    {
        vol.Required("device_id"): _str_max(_ID_MAX),
        # Not `id`: that is the WebSocket message's own id.
        vol.Required("announcement_id"): _str_max(_ID_MAX),
    },
)
async def ws_announcement_dismiss(hass, connection, msg_id, data, entry, store) -> None:
    """Hide an announcement on one display: its bound user, or an admin."""
    device_id = _own_device(connection, store, data["device_id"])
    try:
        store.announcements.dismiss(device_id, data["announcement_id"])
    except AnnouncementError as err:
        raise _announcement_refused(err) from None
    connection.send_result(msg_id, {})


# ---------------------------------------------------------------------- reading


@_command("home_kiosk/snapshot", {vol.Optional("device_id"): _str_max(_ID_MAX)})
async def ws_snapshot(hass, connection, msg_id, data, entry, store) -> None:
    """Everything a client needs, tombstones included. Rejection counts are not here.

    With `device_id` (the caller's own display, or any for an admin) it also
    carries `announcements` for that display.
    """
    device_id = _own_device(connection, store, data["device_id"]) if "device_id" in data else None
    snap = store.snapshot()
    admin = _is_admin(connection)
    snap["devices"] = [_device_view(d, admin) for d in snap["devices"]]
    if device_id is not None:
        snap["announcements"] = store.announcements.for_device(device_id)
    connection.send_result(msg_id, snap)


@_command(
    "home_kiosk/subscribe",
    {
        vol.Required("after_revision"): _int_min(0),
        vol.Optional("epoch", default=None): _optional_str_max(EPOCH_MAX),
        vol.Optional("device_id"): _str_max(_ID_MAX),
    },
)
async def ws_subscribe(hass, connection, msg_id, data, entry, store) -> None:
    """One replay event, then one event per new revision, until unsubscribed or closed.

    With `device_id` (the caller's own display, or any for an admin), events
    `{announcements: [...]}` also come: the display's whole current list, once
    after the replay and again on every change. They carry no revision.

    Unloading the entry ends the subscription with `{resync: true, ended: true}`.
    """
    subs = hass.data.setdefault(DATA_SUBSCRIPTIONS, {}).setdefault(entry.entry_id, {})
    if sum(1 for conn, _ in subs.values() if conn is connection) >= MAX_SUBSCRIPTIONS_PER_CONNECTION:
        raise _Refused(ERR_LIMIT_EXCEEDED)
    device_id = _own_device(connection, store, data["device_id"]) if "device_id" in data else None
    admin = _is_admin(connection)
    replay = store.changes_since(data["after_revision"], data["epoch"])
    sent = store.revision

    def event_for(changes: list[dict[str, Any]] | None) -> dict[str, Any]:
        if changes is None:
            return {"resync": True}
        return {"revision": sent, "changes": _changes_view(changes, admin)}

    @callback
    def on_change() -> None:
        nonlocal sent
        changes = store.changes_since(sent, store.epoch)
        sent = store.revision
        connection.send_message(websocket_api.event_message(msg_id, event_for(changes)))
        if remove_announcements is not None:
            # A device change (removed, re-bound) may end this display's delivery.
            send_announcements()

    remove_listener = store.async_add_listener(on_change)
    remove_announcements: Callable[[], None] | None = None
    last_announcements: list[dict[str, Any]] | None = None

    @callback
    def send_announcements() -> None:
        nonlocal last_announcements, remove_announcements
        device = store.get_device(device_id)
        user = connection.user
        still_allowed = device is not None and (
            user.is_admin or (device.owner_user_id is not None and device.owner_user_id == user.id)
        )
        # A removed or re-bound display gets an empty list, then nothing more.
        current = store.announcements.for_device(device_id) if still_allowed else []
        if not still_allowed and remove_announcements is not None:
            remove_announcements()
            remove_announcements = None
        if current != last_announcements:
            last_announcements = current
            connection.send_message(
                websocket_api.event_message(msg_id, {"announcements": current})
            )

    token = object()

    @callback
    def unsubscribe() -> None:
        # Home Assistant calls this on unsubscribe_events and on connection close.
        remove_listener()
        if remove_announcements is not None:
            remove_announcements()
        subs.pop(token, None)

    @callback
    def end() -> None:
        if connection.subscriptions.get(msg_id) is unsubscribe:
            del connection.subscriptions[msg_id]
        unsubscribe()
        connection.send_message(
            websocket_api.event_message(msg_id, {"resync": True, "ended": True})
        )

    subs[token] = (connection, end)
    connection.subscriptions[msg_id] = unsubscribe
    connection.send_result(msg_id)
    connection.send_message(websocket_api.event_message(msg_id, event_for(replay)))
    if device_id is not None:
        remove_announcements = store.announcements.add_listener(send_announcements)
        send_announcements()


# ---------------------------------------------------------------------- shared writes


@_command(
    "home_kiosk/apply",
    {vol.Required("edits"): _list_max(MAX_EDITS_PER_APPLY)},
    writer=True,
)
async def ws_apply(hass, connection, msg_id, data, entry, store) -> None:
    """Apply shared edits (writers and admins). Bad edits come back in `rejected`."""
    result = await store.async_apply(data["edits"], connection.user.id)
    connection.send_result(msg_id, {"revision": result.revision, "rejected": result.rejected})


@_command(
    "home_kiosk/publish_catalogue",
    {vol.Required("items"): _list_max(MAX_CATALOGUE)},
    writer=True,
)
async def ws_publish_catalogue(hass, connection, msg_id, data, entry, store) -> None:
    """Replace the festival and holiday catalogue (writers and admins)."""
    revision = await store.async_publish_catalogue(data["items"])
    connection.send_result(msg_id, {"revision": revision})


@_command(
    "home_kiosk/announce",
    {
        # Checked by the board; any bad value is invalid_format.
        vol.Required("text"): object,
        vol.Required("targets"): object,
        vol.Optional("speak", default=False): object,
        vol.Optional("duration_s", default=None): object,
    },
    writer=True,
)
async def ws_announce(hass, connection, msg_id, data, entry, store) -> None:
    """Send a message to displays (writers and admins). The text is never logged."""
    try:
        announcement_id = store.announcements.announce(
            data["text"],
            data["targets"],
            data["speak"],
            data["duration_s"],
            user_id=connection.user.id,
            known_devices=(d.device_id for d in store.devices),
        )
    except AnnouncementError as err:
        raise _announcement_refused(err) from None
    connection.send_result(msg_id, {"id": announcement_id})


@_command(
    "home_kiosk/announcement_cancel",
    {vol.Required("announcement_id"): _str_max(_ID_MAX)},
    writer=True,
)
async def ws_announcement_cancel(hass, connection, msg_id, data, entry, store) -> None:
    """End an announcement now (writers and admins)."""
    try:
        store.announcements.cancel(data["announcement_id"])
    except AnnouncementError as err:
        raise _announcement_refused(err) from None
    connection.send_result(msg_id, {})


@_command("home_kiosk/announcements", {}, writer=True)
async def ws_announcements(hass, connection, msg_id, data, entry, store) -> None:
    """Every active announcement, with targets and dismissals (writers and admins)."""
    connection.send_result(msg_id, {"announcements": store.announcements.overview()})


# ---------------------------------------------------------------------- admin only


@_command(
    "home_kiosk/rename_device",
    {
        vol.Required("device_id"): _str_max(_ID_MAX),
        vol.Required("name"): _str_max(DEVICE_NAME_MAX),
    },
    admin=True,
    api_version_required=False,
)
async def ws_rename_device(hass, connection, msg_id, data, entry, store) -> None:
    """Rename a device (admin)."""
    device_id = validate_uuid4(data["device_id"])
    revision = await store.async_rename_device(device_id, data["name"])
    connection.send_result(msg_id, {"revision": revision})


@_command(
    "home_kiosk/remove_device",
    {vol.Required("device_id"): _str_max(_ID_MAX)},
    admin=True,
    api_version_required=False,
)
async def ws_remove_device(hass, connection, msg_id, data, entry, store) -> None:
    """Forget a device and its binding (admin)."""
    device_id = validate_uuid4(data["device_id"])
    revision = await store.async_remove_device(device_id)
    connection.send_result(msg_id, {"revision": revision})


@_command(
    "home_kiosk/set_writers",
    {vol.Required("user_ids"): _list_max(MAX_WRITERS)},
    admin=True,
    api_version_required=False,
)
async def ws_set_writers(hass, connection, msg_id, data, entry, store) -> None:
    """Choose who may write shared data (admin). Every id must be an active, real user."""
    user_ids: list[str] = []
    for user_id in data["user_ids"]:
        _str_max(_ID_MAX)(user_id)
        if user_id not in user_ids:
            user_ids.append(user_id)
    tv_user_id = entry.data.get(CONF_TV_USER_ID)
    if isinstance(tv_user_id, str) and tv_user_id in user_ids:
        raise _Refused(ERR_TV_USER_NOT_ALLOWED)
    for user_id in user_ids:
        user = await hass.auth.async_get_user(user_id)
        if user is None or not user.is_active or user.system_generated:
            raise _Refused(ERR_NOT_FOUND)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_WRITER_USER_IDS: user_ids}
    )
    _LOGGER.debug("Writers set: %d users", len(user_ids))
    connection.send_result(msg_id, {"user_ids": user_ids})


@_command("home_kiosk/sync_status", {}, admin=True, api_version_required=False)
async def ws_sync_status(hass, connection, msg_id, data, entry, store) -> None:
    """Refused-edit counts per user id (admin). Counts only, never content."""
    connection.send_result(msg_id, {"rejections": dict(store.rejection_counts)})


@_command("home_kiosk/writers", {}, admin=True, api_version_required=False)
async def ws_writers(hass, connection, msg_id, data, entry, store) -> None:
    """Writer user ids, the TV user id (never a writer) and the kiosk user id (admin)."""
    tv_user_id = entry.data.get(CONF_TV_USER_ID)
    kiosk_user_id = entry.data.get(CONF_KIOSK_USER_ID)
    connection.send_result(
        msg_id,
        {
            "user_ids": list(entry.options.get(CONF_WRITER_USER_IDS, [])),
            "tv_user_id": tv_user_id if isinstance(tv_user_id, str) else None,
            "kiosk_user_id": kiosk_user_id if isinstance(kiosk_user_id, str) else None,
        },
    )


# ---------------------------------------------------------------------- TV pairing (admin)

# A pairing code is 6 digits; the format is checked by the manager, so a
# malformed code counts as a wrong one.
_CODE_MAX = 16


def _pairing(hass: HomeAssistant, entry: ConfigEntry) -> PairingManager:
    manager = hass.data.get(DATA_PAIRING, {}).get(entry.entry_id)
    if manager is None:
        raise _Refused(ERR_NOT_FOUND)
    return manager


@_command("home_kiosk/pair_pending", {}, admin=True, api_version_required=False)
async def ws_pair_pending(hass, connection, msg_id, data, entry, store) -> None:
    """TVs waiting for a code: age and address only, never the code (admin)."""
    connection.send_result(msg_id, {"pending": _pairing(hass, entry).pending()})


@_command(
    "home_kiosk/pair_approve",
    {
        vol.Required("code"): _str_max(_CODE_MAX),
        vol.Required("name"): _str_max(DEVICE_NAME_MAX),
    },
    admin=True,
    api_version_required=False,
)
async def ws_pair_approve(hass, connection, msg_id, data, entry, store) -> None:
    """Approve the TV showing `code` and name it (admin)."""
    try:
        result = await _pairing(hass, entry).approve(data["code"], data["name"], connection.user)
    except PairingError as err:
        code = err.code if err.code in _MESSAGES else ERR_INVALID_FORMAT
        raise _Refused(code) from None
    connection.send_result(msg_id, result)


@_command("home_kiosk/pair_cancel_all", {}, admin=True, api_version_required=False)
async def ws_pair_cancel_all(hass, connection, msg_id, data, entry, store) -> None:
    """Cancel every open pairing and invite, and revoke uncollected tokens (admin)."""
    _pairing(hass, entry).cancel_all()
    connection.send_result(msg_id, {})


# ---------------------------------------------------------------------- invite pairing (admin)


def _invite_refused(err: PairingError) -> _Refused:
    return _Refused(err.code if err.code in _MESSAGES else ERR_INVALID_FORMAT)


@_command(
    "home_kiosk/invite_create",
    {vol.Required("role"): _str_max(_KIND_MAX)},
    admin=True,
    api_version_required=False,
)
async def ws_invite_create(hass, connection, msg_id, data, entry, store) -> None:
    """Open a one-time invite for `role` (admin). The answer is the only copy of it."""
    try:
        result = await _pairing(hass, entry).create_invite(data["role"], connection.user)
    except PairingError as err:
        raise _invite_refused(err) from None
    connection.send_result(msg_id, result)


@_command("home_kiosk/invite_pending", {}, admin=True, api_version_required=False)
async def ws_invite_pending(hass, connection, msg_id, data, entry, store) -> None:
    """Open invites: age and role only, never the invite (admin)."""
    connection.send_result(msg_id, {"pending": _pairing(hass, entry).pending_invites()})


@_command("home_kiosk/invite_cancel_all", {}, admin=True, api_version_required=False)
async def ws_invite_cancel_all(hass, connection, msg_id, data, entry, store) -> None:
    """Cancel every open invite (admin)."""
    _pairing(hass, entry).cancel_invites()
    connection.send_result(msg_id, {})


_COMMANDS = (
    ws_register,
    ws_device_settings,
    ws_device_details,
    ws_announcement_dismiss,
    ws_announce,
    ws_announcement_cancel,
    ws_announcements,
    ws_snapshot,
    ws_subscribe,
    ws_apply,
    ws_publish_catalogue,
    ws_rename_device,
    ws_remove_device,
    ws_set_writers,
    ws_sync_status,
    ws_writers,
    ws_pair_pending,
    ws_pair_approve,
    ws_pair_cancel_all,
    ws_invite_create,
    ws_invite_pending,
    ws_invite_cancel_all,
)


@callback
def async_end_subscriptions(hass: HomeAssistant, entry_id: str) -> None:
    """End every subscription to this entry's store (on unload), so clients resync."""
    subs = hass.data.get(DATA_SUBSCRIPTIONS, {}).pop(entry_id, {})
    for _, end in list(subs.values()):
        end()
    if not hass.data.get(DATA_SUBSCRIPTIONS):
        hass.data.pop(DATA_SUBSCRIPTIONS, None)
    if subs:
        _LOGGER.debug("Ended %d subscriptions", len(subs))


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register every home_kiosk/* command. Safe to call again on reload."""
    for command in _COMMANDS:
        websocket_api.async_register_command(hass, command)
