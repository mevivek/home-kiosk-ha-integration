"""Pair a display: a TV with a 6-digit code, or any display with an invite.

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

Invites: an admin creates a one-time invite (`home_kiosk/invite_create`, the
panel shows it as a QR code for 5 minutes) with a role the admin picks. A new
display redeems it with `POST /api/home_kiosk/pair {"action": "redeem"}` and
gets its own long-lived token in that answer. `writer` signs the display in as
the shared non-admin, `local_only` `Home Kiosk` user (created on the first
writer invite and added to the writer list by it), device kind `kiosk`;
`read_only` uses the TV user, device kind `tv`. An invite is single use
(consumed before the token is minted), expires after 300 s, at most 3 are open
(a new one drops the oldest) and they live in memory only. The display must
call `home_kiosk/register` with the new token within 120 s, else the token and
the device record the redeem created are revoked. An invite never re-pairs a
known display (`device_exists`): an admin removes it first; only a redeem
still waiting for its `register` may be redeemed again. Never logged or in a
repr: invites, tokens, device ids, names.

Design note: every writer kiosk signs in as the one shared `Home Kiosk` user,
each with its own refresh token (revocable alone). In Home Assistant's terms
they are the same user, so one kiosk's token may act for the others' device
records (settings, register) and, like any non-admin user, read entity states
and call services. `writer` only means it may edit Home Kiosk's shared data.

Code, invite and token lifetimes and the rate windows run on a monotonic
clock, so a wall-clock step (NTP, a manual change) can neither extend nor cut
them short.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
import logging
import re
import secrets
import time
from typing import Any

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN, RefreshToken, User
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
import voluptuous as vol

from .auth import is_writer
from .const import (
    API_VERSION,
    CONF_KIOSK_USER_ID,
    CONF_TV_USER_ID,
    CONF_WRITER_USER_IDS,
    DEVICE_KIND_KIOSK,
    DEVICE_KIND_TV,
    DOMAIN,
    ERR_DEVICE_EXISTS,
    ERR_DEVICE_KIND_MISMATCH,
    ERR_INVALID_CODE,
    ERR_INVALID_FORMAT,
    ERR_INVALID_INVITE,
    ERR_LIMIT_EXCEEDED,
    ERR_TOO_MANY_DEVICES,
    ERR_TOO_MANY_TVS,
    ERR_TV_USER_INACTIVE,
    ERR_TV_USER_NOT_READ_ONLY,
    ERR_UNAUTHORIZED,
    ERR_UNAVAILABLE,
    INVITE_MAX_OPEN,
    INVITE_ROLE_READ_ONLY,
    INVITE_ROLE_WRITER,
    INVITE_ROLES,
    INVITE_TTL,
    KIOSK_USER_NAME,
    MAX_DEVICES,
    MAX_DEVICES_PER_NON_WRITER,
    MAX_WRITERS,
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
from .store import KioskStore, KioskStoreError

_LOGGER = logging.getLogger(__name__)

# entry_id -> PairingManager for every loaded entry.
DATA_PAIRING = f"{DOMAIN}_pairing"

# ASCII classes only: Python's \d matches non-ASCII digits.
_CODE_RE = re.compile(r"^[0-9]{6}$")
# secrets.token_urlsafe(24): 32 characters, ASCII only.
_INVITE_RE = re.compile(r"^[A-Za-z0-9_-]{32}$")
# Never a valid invite (not in the alphabet), compared when the shape is wrong.
_NO_INVITE = "!" * 32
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


@dataclass(slots=True, eq=False, repr=False)
class _Invite:
    secret: str | None = field(repr=False)
    role: str
    # Monotonic seconds.
    created: float

    def __repr__(self) -> str:
        return f"_Invite(role={self.role!r}, created={self.created!r})"


@dataclass(slots=True, eq=False, repr=False)
class _Unconfirmed:
    """A token handed out by a redeem that its display has not yet used to register."""

    device_id: str = field(repr=False)
    user_id: str = field(repr=False)
    refresh_id: str | None = field(repr=False)
    created_device: bool
    # Monotonic seconds.
    issued: float
    cancel_timer: CALLBACK_TYPE | None = None

    def __repr__(self) -> str:
        return f"_Unconfirmed(created_device={self.created_device!r}, issued={self.issued!r})"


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
        self._invites: list[_Invite] = []
        # device_id -> the token a redeem handed out, until `register` confirms it.
        self._unconfirmed: dict[str, _Unconfirmed] = {}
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
        """Cancel every open pairing and invite; revoke uncollected and unconfirmed tokens."""
        count = len(self._open)
        for pairing in list(self._open):
            self._drop(pairing)
        if count:
            _LOGGER.debug("Pair cancel all: %d cancelled", count)
        self.cancel_invites()
        for record in list(self._unconfirmed.values()):
            self._revoke_unconfirmed(record)

    async def shutdown(self) -> None:
        """On unload: cancel everything, revoke unconfirmed tokens, forget the rate counts."""
        async with self._lock:
            self.cancel_all()
        self.limiter.clear()

    # ------------------------------------------------------------------ invites

    async def create_invite(self, role: str, admin_user: User) -> dict[str, Any]:
        """Open a one-time invite for `role`; the only place its secret leaves memory.

        Raises PairingError `unauthorized` (not an admin), `invalid_format`
        (unknown role), `unavailable` (the kiosk user is an admin, disabled or
        the TV user), `limit_exceeded` (the writer list is full),
        `tv_user_inactive` or `tv_user_not_read_only`.
        """
        if admin_user is None or not admin_user.is_admin:
            raise PairingError(ERR_UNAUTHORIZED)
        if not isinstance(role, str) or role not in INVITE_ROLES:
            raise PairingError(ERR_INVALID_FORMAT)
        async with self._lock:
            if role == INVITE_ROLE_WRITER:
                await self._grant_kiosk_user()
            else:
                user = await self._tv_user()
                if not user.is_active:
                    _LOGGER.debug("Invite refused: %s", ERR_TV_USER_INACTIVE)
                    raise PairingError(ERR_TV_USER_INACTIVE)
                if is_writer(self.entry, user):
                    _LOGGER.debug("Invite refused: %s", ERR_TV_USER_NOT_READ_ONLY)
                    raise PairingError(ERR_TV_USER_NOT_READ_ONLY)
            self._expire_invites()
            while len(self._invites) >= INVITE_MAX_OPEN:
                self._drop_invite(self._invites[0])
                _LOGGER.debug("Invite dropped: the oldest made room")
            invite = _Invite(secret=secrets.token_urlsafe(24), role=role, created=self._clock())
            self._invites.append(invite)
            _LOGGER.debug("Invite created: %d open", len(self._invites))
            return {"invite": invite.secret, "expires_in": INVITE_TTL, "role": role}

    @callback
    def pending_invites(self) -> list[dict[str, Any]]:
        """Open invites: age and role only, never the secret."""
        self._expire_invites()
        now = self._clock()
        return [
            {"age_s": max(0, int(now - invite.created)), "role": invite.role}
            for invite in self._invites
        ]

    @property
    def open_invites(self) -> int:
        """How many invites are open (a count for diagnostics)."""
        self._expire_invites()
        return len(self._invites)

    @callback
    def cancel_invites(self) -> None:
        """Cancel every open invite."""
        count = len(self._invites)
        for invite in list(self._invites):
            self._drop_invite(invite)
        if count:
            _LOGGER.debug("Invite cancel all: %d cancelled", count)

    async def redeem(self, invite: Any, device_id: str, name: str) -> dict[str, Any]:
        """Trade an open invite for the display's own long-lived token.

        `device_id` and `name` must be valid already (vol.Invalid otherwise).
        Raises PairingError `invalid_invite` for any unknown, expired, used,
        cancelled or malformed invite, and `unavailable`, `too_many_devices` or
        `device_kind_mismatch` (the invite is kept) when this display cannot
        be paired with it.
        """
        device_id = validate_uuid4(device_id)
        name = validate_device_name(name)
        async with self._lock:
            return await self._redeem(invite, device_id, name)

    async def _redeem(self, invite: Any, device_id: str, name: str) -> dict[str, Any]:
        self._expire_invites()
        self._expire_unconfirmed()
        candidate = (
            invite if isinstance(invite, str) and _INVITE_RE.fullmatch(invite) else _NO_INVITE
        )
        match: _Invite | None = None
        for open_invite in self._invites:
            if open_invite.secret is None:
                continue
            # Compare against every open invite, with no early exit.
            if _same(open_invite.secret, candidate) and match is None:
                match = open_invite
        if match is None:
            _LOGGER.debug("Redeem refused: %s", ERR_INVALID_INVITE)
            raise PairingError(ERR_INVALID_INVITE)

        role = match.role
        kind = DEVICE_KIND_KIOSK if role == INVITE_ROLE_WRITER else DEVICE_KIND_TV
        user = await self._redeem_user(role)
        # A known display is never taken over or re-keyed by an invite: an admin
        # removes it first. Only a redeem still waiting for its `register`
        # (its answer may have been lost) may be redeemed again.
        previous = self._unconfirmed.get(device_id)
        retry = previous is not None and previous.created_device
        if self.store.get_device(device_id) is not None and not retry:
            _LOGGER.debug("Redeem refused: %s", ERR_DEVICE_EXISTS)
            raise PairingError(ERR_DEVICE_EXISTS)
        others = [d for d in self.store.devices if d.device_id != device_id]
        if role == INVITE_ROLE_READ_ONLY:
            owned = sum(1 for d in others if d.owner_user_id == user.id)
            if owned >= MAX_DEVICES_PER_NON_WRITER:
                _LOGGER.debug("Redeem refused: %s", ERR_TOO_MANY_DEVICES)
                raise PairingError(ERR_TOO_MANY_DEVICES)
        if len(others) >= MAX_DEVICES:
            _LOGGER.debug("Redeem refused: %s", ERR_TOO_MANY_DEVICES)
            raise PairingError(ERR_TOO_MANY_DEVICES)
        if match not in self._invites:
            # Cancelled or replaced while the user was fetched.
            raise PairingError(ERR_INVALID_INVITE)

        # Every check passed. A retried redeem's first token and device go now.
        if previous is not None:
            self._revoke_unconfirmed(previous)
        if self.store.get_device(device_id) is not None:
            # Its first redeem's device record could not be removed.
            _LOGGER.debug("Redeem refused: %s", ERR_DEVICE_EXISTS)
            raise PairingError(ERR_DEVICE_EXISTS)
        try:
            self.store.check_paired_device(device_id, kind)
        except KioskStoreError as err:
            known = (ERR_TOO_MANY_DEVICES, ERR_DEVICE_KIND_MISMATCH)
            code = err.code if err.code in known else ERR_UNAVAILABLE
            _LOGGER.debug("Redeem refused: %s", code)
            raise PairingError(code) from None
        # Defensive: a token the store still records for this unknown device id.
        self.store.revoke_paired_token(device_id)

        base_name = KIOSK_USER_NAME if role == INVITE_ROLE_WRITER else TV_USER_NAME
        client_name = f"{base_name} {device_id}"
        for stale in list(user.refresh_tokens.values()):
            # A token with this name that the store lost track of would block minting.
            if (
                stale.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
                and stale.client_name == client_name
            ):
                self.hass.auth.async_remove_refresh_token(stale)

        # The invite is used up only once the token and device exist. Redeems
        # are serialised by the lock, so no second redeem can use it meanwhile;
        # a cancel during the awaits below is caught by the re-check.
        refresh: RefreshToken | None = None
        try:
            refresh = await self.hass.auth.async_create_refresh_token(
                user,
                client_name=client_name,
                token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
                access_token_expiration=TV_TOKEN_LIFETIME,
            )
            token = self.hass.auth.async_create_access_token(refresh)
            if match not in self._invites:
                raise PairingError(ERR_INVALID_INVITE)
            self.store.set_paired_token(device_id, refresh.id)
            await self.store.async_add_paired_device(device_id, name, user.id, kind)
        except (PairingError, vol.Invalid, KioskStoreError):
            self._roll_back_redeem(device_id, refresh)
            raise
        except Exception:  # noqa: BLE001 - logged below, answered as `unavailable`
            self._roll_back_redeem(device_id, refresh)
            # Fixed text only: the error could carry the token's client name.
            _LOGGER.warning("Redeem failed: the display's token could not be issued")
            raise PairingError(ERR_UNAVAILABLE) from None
        except BaseException:
            self._roll_back_redeem(device_id, refresh)
            raise
        # Single use: gone now, and never restored.
        self._drop_invite(match)
        created_device = True

        record = _Unconfirmed(
            device_id=device_id,
            user_id=user.id,
            refresh_id=refresh.id,
            created_device=created_device,
            issued=self._clock(),
        )
        record.cancel_timer = async_call_later(
            self.hass, PAIR_TOKEN_TTL, partial(self._on_unconfirmed_timer, record)
        )
        self._unconfirmed[device_id] = record
        _LOGGER.debug("Invite redeemed: %s, %d open", role, len(self._invites))
        return {
            "token": token,
            "device_id": device_id,
            "name": name,
            "role": role,
            "api_version": API_VERSION,
        }

    @callback
    def _roll_back_redeem(self, device_id: str, refresh: RefreshToken | None) -> None:
        """Undo a redeem that failed after its checks: its token and its new device."""
        if refresh is None:
            return
        ours = self.store.paired_token_id(device_id) in (None, refresh.id)
        self.store.revoke_paired_token(device_id, only_id=refresh.id)
        if self.hass.auth.async_get_refresh_token(refresh.id) is not None:
            self.hass.auth.async_remove_refresh_token(refresh)
        # Every redeem that gets this far makes a new device record.
        if ours and self.store.get_device(device_id) is not None:
            self.store.forget_device(device_id)

    @callback
    def confirm(self, device_id: str, user_id: str | None, refresh_id: str | None) -> None:
        """A display registered: keep the token a redeem gave it, if it is that token.

        Called after every successful `home_kiosk/register`; anything that is
        not the redeemed token of that device's user changes nothing.
        """
        record = self._unconfirmed.get(device_id)
        if record is None or user_id != record.user_id or refresh_id is None:
            return
        if record.refresh_id is None or not _same(record.refresh_id, refresh_id):
            return
        if self._clock() - record.issued >= PAIR_TOKEN_TTL:
            self._revoke_unconfirmed(record)
            return
        del self._unconfirmed[device_id]
        self._cancel_timer(record)
        record.refresh_id = None
        _LOGGER.debug("Redeemed token confirmed")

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

    # ------------------------------------------------------------------ invite internals

    async def _grant_kiosk_user(self) -> User:
        """The `Home Kiosk` user (created when missing), listed as a writer."""
        user: User | None = None
        user_id = self.entry.data.get(CONF_KIOSK_USER_ID)
        if isinstance(user_id, str):
            user = await self.hass.auth.async_get_user(user_id)
        orphan: str | None = None
        if user is None:
            # The kiosk user was deleted: its old id must not stay a writer.
            orphan = user_id if isinstance(user_id, str) else None
            user = await self.hass.auth.async_create_user(
                KIOSK_USER_NAME, group_ids=[GROUP_ID_USER], local_only=True
            )
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, CONF_KIOSK_USER_ID: user.id}
            )
            _LOGGER.debug("Created the kiosk user")
        if not self._kiosk_user_usable(user):
            _LOGGER.debug("Invite refused: %s", ERR_UNAVAILABLE)
            raise PairingError(ERR_UNAVAILABLE)
        writers = self.entry.options.get(CONF_WRITER_USER_IDS)
        writers = list(writers) if isinstance(writers, list) else []
        if orphan is not None and orphan in writers:
            writers = [w for w in writers if w != orphan]
            self.hass.config_entries.async_update_entry(
                self.entry, options={**self.entry.options, CONF_WRITER_USER_IDS: writers}
            )
            _LOGGER.debug("Dropped a deleted kiosk user from the writers")
        if user.id not in writers:
            if len(writers) >= MAX_WRITERS:
                _LOGGER.debug("Invite refused: %s", ERR_LIMIT_EXCEEDED)
                raise PairingError(ERR_LIMIT_EXCEEDED)
            self.hass.config_entries.async_update_entry(
                self.entry,
                options={**self.entry.options, CONF_WRITER_USER_IDS: [*writers, user.id]},
            )
            _LOGGER.debug("Kiosk user added to the writers")
        return user

    def _kiosk_user_usable(self, user: User) -> bool:
        """Active, not an admin, not a system user and never the TV user."""
        return (
            user.is_active
            and not user.is_admin
            and not user.is_owner
            and not user.system_generated
            and user.id != self.entry.data.get(CONF_TV_USER_ID)
        )

    async def _redeem_user(self, role: str) -> User:
        """The user a redeem signs in as. Never created here: the invite did that."""
        if role == INVITE_ROLE_WRITER:
            user_id = self.entry.data.get(CONF_KIOSK_USER_ID)
        else:
            user_id = self.entry.data.get(CONF_TV_USER_ID)
        user = await self.hass.auth.async_get_user(user_id) if isinstance(user_id, str) else None
        if user is None:
            usable = False
        elif role == INVITE_ROLE_WRITER:
            writers = self.entry.options.get(CONF_WRITER_USER_IDS)
            usable = (
                self._kiosk_user_usable(user)
                and isinstance(writers, list)
                and user.id in writers
            )
        else:
            usable = (
                user.is_active and not user.system_generated and not is_writer(self.entry, user)
            )
        if not usable:
            _LOGGER.debug("Redeem refused: %s", ERR_UNAVAILABLE)
            raise PairingError(ERR_UNAVAILABLE)
        assert user is not None
        return user

    @callback
    def _expire_invites(self) -> None:
        now = self._clock()
        expired = [i for i in self._invites if now - i.created >= INVITE_TTL]
        for invite in expired:
            self._drop_invite(invite)
        if expired:
            _LOGGER.debug("Invite expired: %d", len(expired))

    @callback
    def _drop_invite(self, invite: _Invite) -> None:
        if invite in self._invites:
            self._invites.remove(invite)
        invite.secret = None

    @callback
    def _expire_unconfirmed(self) -> None:
        now = self._clock()
        for record in list(self._unconfirmed.values()):
            if now - record.issued >= PAIR_TOKEN_TTL:
                self._revoke_unconfirmed(record)

    @callback
    def _on_unconfirmed_timer(self, record: _Unconfirmed, _now: datetime) -> None:
        # The loop may fire a hair early; the token's time is up regardless.
        record.cancel_timer = None
        if self._unconfirmed.get(record.device_id) is record:
            self._revoke_unconfirmed(record)
        self._expire_unconfirmed()

    @staticmethod
    def _cancel_timer(record: _Unconfirmed) -> None:
        if record.cancel_timer is not None:
            record.cancel_timer()
            record.cancel_timer = None

    @callback
    def _revoke_unconfirmed(self, record: _Unconfirmed) -> None:
        """Revoke a redeemed token never confirmed, and the device record the redeem made."""
        if self._unconfirmed.get(record.device_id) is record:
            del self._unconfirmed[record.device_id]
        self._cancel_timer(record)
        refresh_id, record.refresh_id = record.refresh_id, None
        if refresh_id is None:
            return
        # Only this redeem's token: a newer pairing of the device is left alone.
        ours = self.store.paired_token_id(record.device_id) in (None, refresh_id)
        self.store.revoke_paired_token(record.device_id, only_id=refresh_id)
        refresh = self.hass.auth.async_get_refresh_token(refresh_id)
        if refresh is not None:
            self.hass.auth.async_remove_refresh_token(refresh)
        if ours and record.created_device and self.store.get_device(record.device_id) is not None:
            self.store.forget_device(record.device_id)
        _LOGGER.debug("Revoked an unconfirmed redeemed token")
