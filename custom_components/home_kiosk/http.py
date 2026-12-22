"""POST /api/home_kiosk/pair: the unauthenticated pairing endpoint.

Actions `start`, `poll` and `cancel` pair a TV with a code; `redeem` trades
an admin's one-time invite for a display's own token (see `pairing.py`).

Order of checks: the caller must be on the local network and not come in
through Home Assistant Cloud remote access (else 403 `not_local`, before
anything else), the body must be at most 1 KiB of JSON
naming a known action (else 400), the caller's per-action rate must allow it
(else 429), then the action's fields are checked and the work is done.

Every response is JSON with `Cache-Control: no-store`. A poll for a pair id
that expired, was cancelled, was already collected or never existed gets the
same 404 answer. Nothing a caller sends is echoed or logged.

A redeem checks `api_version` (else 426) and the device id and name (else
400) before the invite is looked at, so an old app cannot use up an invite.
Every invite failure (unknown, expired, used, cancelled, malformed or
missing) is the same 404 `invalid_invite`. `409` (`unavailable`,
`device_exists`, `too_many_devices`, `device_kind_mismatch`) is only for a
valid invite, and keeps it. A known display is re-paired only after an admin
removes it.
"""

from __future__ import annotations

from ipaddress import ip_address
import json
import logging
import re
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import is_cloud_connection
from homeassistant.util.network import is_local

from .const import API_VERSION, DOMAIN, ERR_INVALID_INVITE, PAIR_BODY_MAX
from .models import validate_device_name, validate_uuid4
from .pairing import DATA_PAIRING, PairingError, PairingManager

_LOGGER = logging.getLogger(__name__)

_VIEW_REGISTERED_KEY = f"{DOMAIN}_pair_view_registered"
# secrets.token_urlsafe(32): 43 characters, ASCII only.
_PAIR_ID_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_FIELDS = {
    "start": {"action", "device_id", "api_version"},
    "poll": {"action", "pair_id"},
    "cancel": {"action", "pair_id"},
    "redeem": {"action", "invite", "device_id", "device_name", "api_version"},
}


def _reply(data: dict[str, Any], status: int = 200) -> web.Response:
    return web.Response(
        text=json.dumps(data),
        status=status,
        content_type="application/json",
        headers={"Cache-Control": "no-store"},
    )


def _bad() -> web.Response:
    return _reply({"error": "bad_request"}, 400)


def _remote_is_local(hass: HomeAssistant, remote: str | None) -> bool:
    """True for a local-network caller, as Home Assistant's own local-only check.

    A Cloud remote-UI request reaches HA from a local socket, so it is refused
    by `is_cloud_connection` first, exactly as `async_user_not_allowed_do_auth`
    (homeassistant/components/http/auth_util.py) does for local-only users.
    """
    if is_cloud_connection(hass):
        return False
    if not remote:
        return False
    try:
        return is_local(ip_address(remote))
    except ValueError:
        return False


async def _read_body(request: web.Request) -> bytes | None:
    """The body, or None when it is over PAIR_BODY_MAX (read no further)."""
    if request.content_length is not None and request.content_length > PAIR_BODY_MAX:
        return None
    data = bytearray()
    while True:
        chunk = await request.content.read(PAIR_BODY_MAX + 1 - len(data))
        if not chunk:
            return bytes(data)
        data += chunk
        if len(data) > PAIR_BODY_MAX:
            return None


def _manager(hass: HomeAssistant) -> PairingManager | None:
    managers: dict[str, PairingManager] = hass.data.get(DATA_PAIRING, {})
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (manager := managers.get(entry.entry_id)) is not None:
            return manager
    return None


def _pair_id(body: dict[str, Any]) -> str | None:
    value = body.get("pair_id")
    if isinstance(value, str) and _PAIR_ID_RE.fullmatch(value):
        return value
    return None


class PairView(HomeAssistantView):
    """Start, poll or cancel a TV pairing."""

    url = "/api/home_kiosk/pair"
    name = "api:home_kiosk:pair"
    requires_auth = False
    cors_allowed = False

    async def post(self, request: web.Request) -> web.Response:
        """Handle one pairing request."""
        hass = request.app[KEY_HASS]
        remote = request.remote
        if not _remote_is_local(hass, remote):
            _LOGGER.debug("Pair request refused: not_local")
            return _reply({"error": "not_local"}, 403)
        assert remote is not None

        raw = await _read_body(request)
        if raw is None:
            _LOGGER.debug("Pair request refused: body too large")
            return _bad()
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            _LOGGER.debug("Pair request refused: bad JSON")
            return _bad()
        if not isinstance(body, dict):
            return _bad()
        action = body.get("action")
        if not isinstance(action, str) or action not in _FIELDS:
            return _bad()

        manager = _manager(hass)
        if manager is None:
            _LOGGER.debug("Pair request refused: not loaded")
            return _reply({"error": "not_loaded"}, 404)
        if not manager.limiter.allow(remote, action):
            _LOGGER.debug("Pair %s refused: rate_limited", action)
            return _reply({"error": "rate_limited"}, 429)
        if set(body) - _FIELDS[action]:
            return _bad()

        if action == "start":
            return self._start(manager, body, remote)
        if action == "redeem":
            return await self._redeem(manager, body)
        pair_id = _pair_id(body)
        if pair_id is None:
            return _bad()
        if action == "poll":
            result = manager.poll(pair_id)
            if result is None:
                return _reply({"status": "unknown"}, 404)
            return _reply(result)
        manager.cancel(pair_id)
        return _reply({"status": "cancelled"})

    @staticmethod
    def _start(manager: PairingManager, body: dict[str, Any], remote: str) -> web.Response:
        version = body.get("api_version")
        if isinstance(version, bool) or not isinstance(version, int):
            return _bad()
        if version != API_VERSION:
            return _reply({"error": "api_version"}, 426)
        try:
            device_id = validate_uuid4(body.get("device_id"))
        except vol.Invalid:
            return _bad()
        try:
            return _reply(manager.start(device_id, remote))
        except PairingError as err:
            return _reply({"error": err.code}, 409)

    @staticmethod
    async def _redeem(manager: PairingManager, body: dict[str, Any]) -> web.Response:
        version = body.get("api_version")
        if isinstance(version, bool) or not isinstance(version, int):
            return _bad()
        if version != API_VERSION:
            return _reply({"error": "api_version"}, 426)
        try:
            device_id = validate_uuid4(body.get("device_id"))
            name = validate_device_name(body.get("device_name"))
        except vol.Invalid:
            return _bad()
        try:
            return _reply(await manager.redeem(body.get("invite"), device_id, name))
        except PairingError as err:
            if err.code == ERR_INVALID_INVITE:
                return _reply({"error": ERR_INVALID_INVITE}, 404)
            return _reply({"error": err.code}, 409)


@callback
def async_register_pair_view(hass: HomeAssistant) -> None:
    """Register the pairing view once per Home Assistant run."""
    if hass.data.get(_VIEW_REGISTERED_KEY) or getattr(hass, "http", None) is None:
        return
    hass.http.register_view(PairView())
    hass.data[_VIEW_REGISTERED_KEY] = True
