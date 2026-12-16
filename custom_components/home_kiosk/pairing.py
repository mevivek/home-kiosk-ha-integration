"""Pair a TV display with a 6-digit code.

The TV calls the unauthenticated `POST /api/home_kiosk/pair` (see `http.py`)
to start a pairing and shows the code; an admin types the code into the panel
(`home_kiosk/pair_approve`); the TV's next poll collects, exactly once, a
long-lived access token for one shared, non-admin, `local_only` TV user.

Every TV gets its own refresh token, named after its device id, so one TV can
be cut off alone. That refresh token is revoked when the TV pairs again, when
the device is removed, and when an approved token is not collected within
120 s (expiry, cancel, a replacing start, cancel-all or unload).

Everything here lives in memory except the TV user id (entry data) and the
paired refresh token ids (the store). Never logged: codes, pair ids, tokens,
names. Logged at debug: counts and outcomes.

Code and token lifetimes and the rate windows run on a monotonic clock, so a
wall-clock step (NTP, a manual change) can neither extend nor cut them short.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import partial
import logging
import re
import secrets
import time
from typing import Any

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN, User
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .auth import is_writer
from .const import (
    CONF_TV_USER_ID,
    DOMAIN,
    ERR_INVALID_CODE,
    ERR_TOO_MANY_TVS,
    ERR_TV_USER_INACTIVE,
    ERR_TV_USER_NOT_READ_ONLY,
    ERR_UNAUTHORIZED,
    MAX_DEVICES_PER_NON_WRITER,
    PAIR_CODE_TTL,
    PAIR_MAX_FAILED,
    PAIR_MAX_OPEN,
    PAIR_POLL_INTERVAL,
    PAIR_RATE,
    PAIR_RATE_WINDOW,
    PAIR_TOKEN_TTL,
    TV_TOKEN_LIFETIME,
    TV_USER_NAME,
)
from .models import validate_device_name, validate_uuid4
from .store import KioskStore

_LOGGER = logging.getLogger(__name__)

# entry_id -> PairingManager for every loaded entry.
DATA_PAIRING = f"{DOMAIN}_pairing"

# ASCII classes only: Python's \d matches non-ASCII digits.
_CODE_RE = re.compile(r"^[0-9]{6}$")
ERR_TOO_MANY_OPEN = "too_many_open"

_PENDING = "pending"
_APPROVED = "approved"


class PairingError(Exception):
    """A pairing call refused with one of the fixed codes."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RateLimiter:
    """Sliding-window request counts per (client, action), in memory.

    At most `max_clients` addresses are tracked; when full, idle ones are
    dropped first and a new address is refused if none are idle.
    """

    def __init__(
        self,
        limits: Mapping[str, int],
        window: float = PAIR_RATE_WINDOW,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = 1024,
    ) -> None:
        self._limits = dict(limits)
        self._window = window
        self._clock = clock
        self._max_clients = max_clients
        self._hits: dict[tuple[str, str], deque[float]] = {}

    def allow(self, client: str, action: str) -> bool:
        """Record one request; False when it is over the limit (not recorded)."""
        limit = self._limits[action]
        now = self._clock()
        key = (client, action)
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self._max_clients:
                self._prune(now)
                if len(self._hits) >= self._max_clients:
                    return False
            hits = self._hits[key] = deque()
        while hits and hits[0] <= now - self._window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    def _prune(self, now: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - self._window]:
            del self._hits[key]

    def clear(self) -> None:
        """Forget every count."""
        self._hits.clear()


@dataclass(slots=True, eq=False)
class _Pairing:
    pair_id: str
    code: str | None
    device_id: str
    remote: str
    # Monotonic seconds.
    started: float
    status: str = _PENDING
    failed: int = 0
    # Set on approval; the token is held in memory only until collected.
    token: str | None = None
    refresh_id: str | None = None
    device_name: str | None = None
    approved_at: float | None = None
    created_device: bool = False
    cancel_timer: CALLBACK_TYPE | None = None


def _same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode("ascii"), b.encode("ascii"))


class PairingManager:
    """Open pairings of one config entry, and the TV user and tokens they mint."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        store: KioskStore,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.store = store
        # Looked up on each call (not bound here) so tests can freeze it.
        self._clock: Callable[[], float] = clock or (lambda: time.monotonic())
        self._open: list[_Pairing] = []
        self._lock = asyncio.Lock()
        self.limiter = RateLimiter(PAIR_RATE, clock=self._clock)

    # ------------------------------------------------------------------ TV side

    @callback
    def start(self, device_id: str, remote: str) -> dict[str, Any]:
        """Open a pairing for `device_id`, replacing one it already has open.

        Raises vol.Invalid for a bad device id and PairingError
        `too_many_open` when 3 are already open.
        """
        validate_uuid4(device_id)
        self._expire()
        for pairing in [p for p in self._open if p.device_id == device_id]:
            self._drop(pairing)
        if len(self._open) >= PAIR_MAX_OPEN:
            _LOGGER.debug("Pair start refused: %s", ERR_TOO_MANY_OPEN)
            raise PairingError(ERR_TOO_MANY_OPEN)
        taken = {p.code for p in self._open if p.code is not None}
        code = f"{secrets.randbelow(1_000_000):06d}"
        while code in taken:
            code = f"{secrets.randbelow(1_000_000):06d}"
        pairing = _Pairing(
            pair_id=secrets.token_urlsafe(32),
            code=code,
            device_id=device_id,
            remote=remote,
            started=self._clock(),
        )
        self._open.append(pairing)
        _LOGGER.debug("Pair started: %d open", len(self._open))
        return {
            "pair_id": pairing.pair_id,
            "code": code,
            "expires_in": PAIR_CODE_TTL,
            "poll_interval": PAIR_POLL_INTERVAL,
        }

    @callback
    def poll(self, pair_id: str) -> dict[str, Any] | None:
        """Pending, or (exactly once) approved with the token. None when unknown."""
        self._expire()
        pairing = self._find(pair_id)
        if pairing is None:
            return None
        if pairing.status == _PENDING:
            return {"status": _PENDING}
        # Collected: the token leaves memory and the pairing is gone.
        result = {
            "status": _APPROVED,
            "token": pairing.token,
            "device_name": pairing.device_name,
        }
        pairing.token = None
        pairing.refresh_id = None
        self._drop(pairing)
        _LOGGER.debug("Pair collected: %d open", len(self._open))
        return result

    @callback
    def cancel(self, pair_id: str) -> None:
        """Cancel a pairing (an unknown id is not an error)."""
        self._expire()
        pairing = self._find(pair_id)
        if pairing is not None:
            self._drop(pairing)
            _LOGGER.debug("Pair cancelled by the TV")

    # ------------------------------------------------------------------ admin side

    @callback
    def pending(self) -> list[dict[str, Any]]:
        """Pairings waiting for a code: age and address only, never the code."""
        self._expire()
        now = self._clock()
        return [
            {"age_s": max(0, int(now - p.started)), "remote": p.remote}
            for p in self._open
            if p.status == _PENDING
        ]

    async def approve(self, code: str, name: str, admin_user: User) -> dict[str, Any]:
        """Approve the pairing showing `code`, naming the TV `name`.

        Raises vol.Invalid for a bad name and PairingError `invalid_code`,
        `tv_user_not_read_only`, `tv_user_inactive`, `too_many_tvs` or
        `unauthorized`; KioskStoreError when the device id is a kiosk or the
        device limit is reached.
        """
        if admin_user is None or not admin_user.is_admin:
            raise PairingError(ERR_UNAUTHORIZED)
        name = validate_device_name(name)
        async with self._lock:
            return await self._approve(code, name)

    async def _approve(self, code: str, name: str) -> dict[str, Any]:
        self._expire()
        candidate = code if isinstance(code, str) and _CODE_RE.fullmatch(code) else "------"
        match: _Pairing | None = None
        for pairing in self._open:
            if pairing.status != _PENDING or pairing.code is None:
                continue
            # Compare against every open code, with no early exit.
            if _same(pairing.code, candidate) and match is None:
                match = pairing
        if match is None:
            self._count_failure()
            raise PairingError(ERR_INVALID_CODE)

        user = await self._tv_user()
        if not user.is_active:
            _LOGGER.debug("Pair approve refused: %s", ERR_TV_USER_INACTIVE)
            raise PairingError(ERR_TV_USER_INACTIVE)
        if is_writer(self.entry, user):
            _LOGGER.debug("Pair approve refused: %s", ERR_TV_USER_NOT_READ_ONLY)
            raise PairingError(ERR_TV_USER_NOT_READ_ONLY)
        device_id = match.device_id
        existing = self.store.get_device(device_id)
        if existing is None or existing.owner_user_id != user.id:
            owned = sum(1 for d in self.store.devices if d.owner_user_id == user.id)
            if owned >= MAX_DEVICES_PER_NON_WRITER:
                _LOGGER.debug("Pair approve refused: %s", ERR_TOO_MANY_TVS)
                raise PairingError(ERR_TOO_MANY_TVS)
        self.store.check_paired_device(device_id)
        if match not in self._open:
            # Replaced, cancelled or expired while the TV user was fetched.
            raise PairingError(ERR_INVALID_CODE)

        # Re-pair: the TV's previous token stops working now.
        self.store.revoke_paired_token(device_id)
        client_name = f"{TV_USER_NAME} {device_id}"
        for stale in list(user.refresh_tokens.values()):
            # A token with this name that the store lost track of would block minting.
            if (
                stale.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
                and stale.client_name == client_name
            ):
                self.hass.auth.async_remove_refresh_token(stale)
        refresh = await self.hass.auth.async_create_refresh_token(
            user,
            client_name=client_name,
            token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
            access_token_expiration=TV_TOKEN_LIFETIME,
        )
        if match not in self._open:
            self.hass.auth.async_remove_refresh_token(refresh)
            raise PairingError(ERR_INVALID_CODE)
        token = self.hass.auth.async_create_access_token(refresh)
        self.store.set_paired_token(device_id, refresh.id)
        try:
            await self.store.async_add_paired_device(device_id, name, user.id)
        except BaseException:
            self.store.revoke_paired_token(device_id, only_id=refresh.id)
            raise

        match.code = None
        match.status = _APPROVED
        match.token = token
        match.refresh_id = refresh.id
        match.device_name = name
        match.approved_at = self._clock()
        match.created_device = existing is None
        match.cancel_timer = async_call_later(
            self.hass, PAIR_TOKEN_TTL, partial(self._on_token_timer, match)
        )
        _LOGGER.debug("Pair approved: %d open", len(self._open))
        return {"device_id": device_id, "name": name}

    @callback
    def cancel_all(self) -> None:
        """Cancel every open pairing and revoke every uncollected token."""
        count = len(self._open)
        for pairing in list(self._open):
            self._drop(pairing)
        if count:
            _LOGGER.debug("Pair cancel all: %d cancelled", count)

    async def shutdown(self) -> None:
        """On unload: cancel everything and forget the rate counts."""
        async with self._lock:
            self.cancel_all()
        self.limiter.clear()

    # ------------------------------------------------------------------ internals

    async def _tv_user(self) -> User:
        user_id = self.entry.data.get(CONF_TV_USER_ID)
        if isinstance(user_id, str):
            user = await self.hass.auth.async_get_user(user_id)
            if user is not None:
                return user
        user = await self.hass.auth.async_create_user(
            TV_USER_NAME, group_ids=[GROUP_ID_USER], local_only=True
        )
        self.hass.config_entries.async_update_entry(
            self.entry, data={**self.entry.data, CONF_TV_USER_ID: user.id}
        )
        _LOGGER.debug("Created the TV user")
        return user

    def _find(self, pair_id: Any) -> _Pairing | None:
        if not isinstance(pair_id, str) or not pair_id.isascii():
            return None
        found = None
        for pairing in self._open:
            if _same(pairing.pair_id, pair_id) and found is None:
                found = pairing
        return found

    @callback
    def _count_failure(self) -> None:
        cancelled = 0
        for pairing in list(self._open):
            if pairing.status != _PENDING:
                continue
            pairing.failed += 1
            if pairing.failed >= PAIR_MAX_FAILED:
                self._drop(pairing)
                cancelled += 1
        _LOGGER.debug("Pair approve refused: %s, %d cancelled", ERR_INVALID_CODE, cancelled)

    @callback
    def _on_token_timer(self, pairing: _Pairing, _now: datetime) -> None:
        # The loop may fire a hair early; the token's time is up regardless.
        pairing.cancel_timer = None
        if pairing in self._open and pairing.status == _APPROVED:
            self._drop(pairing)
            _LOGGER.debug("Pair expired: 1")
        self._expire()

    @callback
    def _expire(self) -> None:
        now = self._clock()
        expired = 0
        for pairing in list(self._open):
            if pairing.status == _PENDING:
                gone = now - pairing.started >= PAIR_CODE_TTL
            else:
                assert pairing.approved_at is not None
                gone = now - pairing.approved_at >= PAIR_TOKEN_TTL
            if gone:
                self._drop(pairing)
                expired += 1
        if expired:
            _LOGGER.debug("Pair expired: %d", expired)

    @callback
    def _drop(self, pairing: _Pairing) -> None:
        """Remove a pairing; if its token was never collected, revoke it."""
        if pairing in self._open:
            self._open.remove(pairing)
        if pairing.cancel_timer is not None:
            pairing.cancel_timer()
            pairing.cancel_timer = None
        pairing.code = None
        pairing.token = None
        if pairing.status == _APPROVED and pairing.refresh_id is not None:
            refresh_id, pairing.refresh_id = pairing.refresh_id, None
            self.store.revoke_paired_token(pairing.device_id, only_id=refresh_id)
            refresh = self.hass.auth.async_get_refresh_token(refresh_id)
            if refresh is not None:
                self.hass.auth.async_remove_refresh_token(refresh)
            device = self.store.get_device(pairing.device_id)
            if pairing.created_device and device is not None:
                self.store.forget_device(pairing.device_id)
            _LOGGER.debug("Revoked an uncollected TV token")
