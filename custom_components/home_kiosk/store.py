"""KioskStore: the integration's shared data, its revision and change log.

Everything is kept in `.storage/home_kiosk`. Home Assistant stamps every
applied change with its own clock, and the last change to reach it wins.
Deleted family dates stay as tombstones for 30 days.

Clients resume with `changes_since(revision, epoch)`. The epoch is a random
token made fresh on every load: the change log lives in memory only, and a
crash before a delayed save can even take the revision backwards, so a client
holding another epoch always takes a full snapshot.

Never log names, dates or tokens here: ids and counts only.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
import copy
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
import logging
import secrets
from types import MappingProxyType
from typing import Any

import voluptuous as vol

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    API_VERSION,
    ART_KIND_NONE,
    CHANGE_LOG_SIZE,
    DEFAULT_DEVICE_NAMES,
    DEFAULT_DIET,
    DEVICE_KIND_TV,
    DIET_OPTIONS,
    MAX_CATALOGUE,
    MAX_DEVICES,
    MAX_EDITS_PER_APPLY,
    MAX_FAMILY_DATES,
    MAX_STORED_DATES,
    OP_DELETE_DATE,
    OP_SET_DIET,
    OP_SET_TOGGLE,
    OP_UPSERT_DATE,
    PURGE_INTERVAL,
    SAVE_DELAY_SECONDS,
    STORAGE_KEY,
    STORAGE_VERSION,
    TOGGLE_ID_SCOPES,
    TOGGLE_SCOPE_ART,
    TOGGLE_SCOPE_ART_ALL,
    TOMBSTONE_TTL,
)
from .announcements import AnnouncementBoard
from .models import (
    Device,
    FamilyDate,
    clean_device_details,
    default_settings,
    normalize_settings,
    validate_app_version,
    validate_catalogue_id,
    validate_catalogue_item,
    validate_device_kind,
    validate_device_name,
    validate_family_date,
    validate_settings,
    validate_uuid4,
)

_LOGGER = logging.getLogger(__name__)

_DEVICE_FIELDS = frozenset(f.name for f in fields(Device))


class KioskStoreError(HomeAssistantError):
    """A store call refused for a reason other than bad input (e.g. unknown device)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """The revision after an apply, and the edits it refused as {index, reason}."""

    revision: int
    rejected: list[dict[str, Any]] = field(default_factory=list)


def _empty_toggles() -> dict[str, Any]:
    toggles: dict[str, Any] = {scope: {} for scope in TOGGLE_ID_SCOPES}
    # None until someone sets it: clients use their bundled default.
    toggles[TOGGLE_SCOPE_ART_ALL] = None
    return toggles


def _check_keys(edit: dict, allowed: set[str]) -> None:
    if set(edit) - allowed:
        raise vol.Invalid("unknown_field")


class KioskStore:
    """Shared family dates, catalogue, toggles, diet and devices."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, STORAGE_KEY, private=True, atomic_writes=True
        )
        self._revision = 0
        self._dates: dict[str, FamilyDate] = {}
        self._catalogue: list[dict[str, Any]] = []
        self._toggles: dict[str, Any] = _empty_toggles()
        self._diet: dict[str, Any] = {"value": DEFAULT_DIET, "updated_at": None}
        self._devices: dict[str, Device] = {}
        self._rejections: dict[str, int] = {}
        # device_id -> the Home Assistant refresh token id minted when that TV
        # was paired. Server-side only: never in a snapshot or change.
        self._paired_tokens: dict[str, str] = {}
        # Memory only. Revisions at or below the floor are no longer replayable.
        self._changes: deque[dict[str, Any]] = deque()
        self._log_floor = 0
        self._epoch = secrets.token_hex(16)
        # True while a change waits for the delayed save.
        self._dirty = False
        self._listeners: list[Callable[[], None]] = []
        self._cancel_purge: CALLBACK_TYPE | None = None
        # Messages to displays; saved with the rest but outside revisions.
        self.announcements = AnnouncementBoard(hass, self._schedule_save)

    # ------------------------------------------------------------------ load/save

    async def async_load(self) -> None:
        """Load saved data, then purge expired tombstones."""
        saved = await self._store.async_load()
        if saved:
            self._revision = int(saved.get("revision", 0))
            self._dates = {
                item["id"]: FamilyDate(**item) for item in saved.get("family_dates", [])
            }
            self._catalogue = list(saved.get("catalogue", []))
            toggles = _empty_toggles()
            toggles.update(saved.get("toggles", {}))
            self._toggles = toggles
            self._diet = dict(
                saved.get("diet", {"value": DEFAULT_DIET, "updated_at": None})
            )
            self._devices = {}
            for item in saved.get("devices", []):
                # Keys a newer release saved are ignored, so going back a
                # version never stops the store from loading.
                device = Device(**{k: v for k, v in item.items() if k in _DEVICE_FIELDS})
                self._devices[device.device_id] = replace(
                    device, settings=normalize_settings(device.kind, device.settings)
                )
            self._rejections = dict(saved.get("rejections", {}))
            self._paired_tokens = {
                str(k): str(v) for k, v in saved.get("paired_tokens", {}).items()
            }
            self.announcements.load(saved.get("announcements", []), self._devices)
        self.announcements.schedule_expiry()
        # The change log did not survive the restart: new epoch, empty log.
        self._changes.clear()
        self._log_floor = self._revision
        self._epoch = secrets.token_hex(16)
        _LOGGER.debug(
            "Loaded revision %d: %d dates, %d devices",
            self._revision,
            len(self._dates),
            len(self._devices),
        )
        self.purge_tombstones(dt_util.utcnow())

    def _data_to_save(self) -> dict[str, Any]:
        # Called by Store when it writes, so the pending change is now saved.
        self._dirty = False
        return {
            "revision": self._revision,
            "family_dates": [d.as_dict() for d in self._dates.values()],
            "catalogue": copy.deepcopy(self._catalogue),
            "toggles": copy.deepcopy(self._toggles),
            "diet": dict(self._diet),
            "devices": [d.as_dict() for d in self._devices.values()],
            "rejections": dict(self._rejections),
            "paired_tokens": dict(self._paired_tokens),
            "announcements": self.announcements.dump(),
        }

    @callback
    def _schedule_save(self) -> None:
        self._dirty = True
        self._store.async_delay_save(self._data_to_save, SAVE_DELAY_SECONDS)

    # ------------------------------------------------------------------ views

    @property
    def revision(self) -> int:
        """The current revision; it goes up once per accepted change."""
        return self._revision

    @property
    def epoch(self) -> str:
        """A random token made fresh on every load. Pass it back to changes_since."""
        return self._epoch

    @property
    def data(self) -> MappingProxyType[str, Any]:
        """A read-only view of the current snapshot."""
        return MappingProxyType(self.snapshot())

    @property
    def family_dates(self) -> tuple[FamilyDate, ...]:
        """All family dates, tombstones included."""
        return tuple(self._dates.values())

    @property
    def devices(self) -> tuple[Device, ...]:
        """All registered devices."""
        return tuple(self._devices.values())

    @property
    def catalogue(self) -> tuple[dict[str, Any], ...]:
        """Current festival and holiday catalogue items (shallow copies)."""
        return tuple(dict(item) for item in self._catalogue)

    @property
    def diet_value(self) -> str:
        """Current household diet value."""
        return str(self._diet.get("value", DEFAULT_DIET))

    def toggle_state(
        self, scope: str, toggle_id: str | None = None, *, default: bool = True
    ) -> bool:
        """Read a toggle value (falling back to `default` when not yet set)."""
        if scope == TOGGLE_SCOPE_ART_ALL:
            entry = self._toggles.get(TOGGLE_SCOPE_ART_ALL)
            return default if entry is None else bool(entry.get("on", default))
        if scope == TOGGLE_SCOPE_ART and toggle_id in self._no_art_ids():
            return False
        scoped = self._toggles.get(scope, {})
        if toggle_id is None or toggle_id not in scoped:
            return default
        return bool(scoped[toggle_id].get("on", default))

    def art_kind(self, item_id: str) -> str | None:
        """The catalogue item's art kind (`scene`, `sparkle`, `none`), or None if not given."""
        for item in self._catalogue:
            if item["id"] == item_id:
                return item.get("art")
        return None

    def _no_art_ids(self) -> set[str]:
        """Catalogue ids whose art kind is `none` (solemn days: never art)."""
        return {item["id"] for item in self._catalogue if item.get("art") == ART_KIND_NONE}

    def _shown_toggles(self) -> dict[str, Any]:
        """Toggles as clients see them: art is never on for an item with no art.

        The stored value is kept, so it comes back if the item's art kind changes.
        """
        toggles = copy.deepcopy(self._toggles)
        art = toggles.get(TOGGLE_SCOPE_ART, {})
        for item_id in self._no_art_ids():
            if item_id in art:
                art[item_id]["on"] = False
        return toggles

    @property
    def rejection_counts(self) -> MappingProxyType[str, int]:
        """How many edits were refused, per user id. Counts only, never content."""
        return MappingProxyType(dict(self._rejections))

    def snapshot(self) -> dict[str, Any]:
        """Everything a client needs for a full resync (a deep copy)."""
        return {
            "api_version": API_VERSION,
            "epoch": self._epoch,
            "revision": self._revision,
            "family_dates": [d.as_dict() for d in self._dates.values()],
            "catalogue": copy.deepcopy(self._catalogue),
            "toggles": self._shown_toggles(),
            "diet": dict(self._diet),
            "devices": [d.as_dict() for d in self._devices.values()],
        }

    def changes_since(self, revision: int, epoch: str | None) -> list[dict[str, Any]] | None:
        """Changes after `revision` in this `epoch`, or None when the client must take a snapshot.

        None when the epoch is not this load's (the client is from before a
        restart), when the revision is older than the kept log, or when it is
        newer than the current revision. Raises ValueError if `revision` is
        not an int.
        """
        if isinstance(revision, bool) or not isinstance(revision, int):
            raise ValueError("revision must be an int")
        if epoch != self._epoch:
            return None
        if revision < self._log_floor or revision > self._revision:
            return None
        return [copy.deepcopy(c) for c in self._changes if c["revision"] > revision]

    @callback
    def async_add_listener(self, cb: Callable[[], None]) -> CALLBACK_TYPE:
        """Call `cb()` after every new revision. Returns the remover."""
        self._listeners.append(cb)

        @callback
        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    # ------------------------------------------------------------------ commit

    @callback
    def _commit(self, changes: list[dict[str, Any]]) -> int:
        """Bump the revision once for these changes, log them, save and notify."""
        self._revision += 1
        for change in changes:
            self._changes.append(copy.deepcopy({"revision": self._revision, **change}))
        while len(self._changes) > CHANGE_LOG_SIZE:
            self._log_floor = self._changes.popleft()["revision"]
        self._schedule_save()
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                _LOGGER.exception("Home Kiosk store listener failed")
        return self._revision

    @staticmethod
    def _now() -> str:
        return dt_util.utcnow().isoformat()

    # ------------------------------------------------------------------ apply

    async def async_apply(self, edits: list[dict], user_id: str) -> ApplyResult:
        """Apply shared edits. Bad items are refused one by one; good ones still apply.

        Raises vol.Invalid (nothing applied) when `edits` is not a list or holds
        more than 100 edits. `user_id` is used only to count refusals.
        """
        if not isinstance(edits, list):
            raise vol.Invalid("invalid_edits")
        if len(edits) > MAX_EDITS_PER_APPLY:
            raise vol.Invalid("too_many_edits")

        now = self._now()
        changes: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        for index, edit in enumerate(edits):
            try:
                changes.extend(self._apply_one(edit, now))
            except vol.Invalid as err:
                rejected.append({"index": index, "reason": err.error_message})

        if rejected:
            self._rejections[user_id] = self._rejections.get(user_id, 0) + len(rejected)
        _LOGGER.debug(
            "Apply: %d edits, %d refused, user %s", len(edits), len(rejected), user_id
        )
        if changes:
            revision = self._commit(changes)
        else:
            revision = self._revision
            if rejected:
                self._schedule_save()
        return ApplyResult(revision=revision, rejected=rejected)

    def _apply_one(self, edit: Any, now: str) -> list[dict[str, Any]]:
        """Apply one edit; return its change records. Raise vol.Invalid to refuse it."""
        if not isinstance(edit, dict):
            raise vol.Invalid("invalid_edit")
        op = edit.get("op")
        if op == OP_UPSERT_DATE:
            return self._upsert_date(edit, now)
        if op == OP_DELETE_DATE:
            return self._delete_date(edit, now)
        if op == OP_SET_TOGGLE:
            return self._set_toggle(edit, now)
        if op == OP_SET_DIET:
            return self._set_diet(edit, now)
        raise vol.Invalid("unknown_op")

    def _upsert_date(self, edit: dict, now: str) -> list[dict[str, Any]]:
        _check_keys(edit, {"op", "date"})
        item = validate_family_date(edit.get("date"))
        existing = self._dates.get(item.id)
        if existing is None and len(self._dates) >= MAX_STORED_DATES:
            # Live dates plus tombstones: bounds storage under create/delete churn.
            raise vol.Invalid("limit_exceeded")
        if existing is None or existing.deleted:
            live = sum(1 for d in self._dates.values() if not d.deleted)
            if live >= MAX_FAMILY_DATES:
                raise vol.Invalid("too_many_dates")
        stamped = replace(item, updated_at=now, deleted=False)
        self._dates[stamped.id] = stamped
        return [{"type": "family_date", "item": stamped.as_dict()}]

    def _delete_date(self, edit: dict, now: str) -> list[dict[str, Any]]:
        _check_keys(edit, {"op", "id"})
        date_id = validate_uuid4(edit.get("id"))
        existing = self._dates.get(date_id)
        if existing is None or existing.deleted:
            # Already gone (or purged): deleting again changes nothing.
            return []
        tomb = replace(existing, updated_at=now, deleted=True)
        self._dates[date_id] = tomb
        return [{"type": "family_date", "item": tomb.as_dict()}]

    def _set_toggle(self, edit: dict, now: str) -> list[dict[str, Any]]:
        scope = edit.get("scope")
        on = edit.get("on")
        if not isinstance(on, bool):
            raise vol.Invalid("invalid_on")
        if scope == TOGGLE_SCOPE_ART_ALL:
            _check_keys(edit, {"op", "scope", "on"})
            self._toggles[TOGGLE_SCOPE_ART_ALL] = {"on": on, "updated_at": now}
            return [{"type": "toggle", "scope": scope, "on": on, "updated_at": now}]
        if scope not in TOGGLE_ID_SCOPES:
            raise vol.Invalid("invalid_scope")
        _check_keys(edit, {"op", "scope", "id", "on"})
        toggle_id = validate_catalogue_id(edit.get("id"))
        scoped = self._toggles[scope]
        # Toggles outlive catalogue ids (kept in case an id returns), so cap them here.
        if toggle_id not in scoped and len(scoped) >= MAX_CATALOGUE:
            raise vol.Invalid("too_many_toggles")
        scoped[toggle_id] = {"on": on, "updated_at": now}
        # Accepted and stored, but art for an item with no art is never shown as on.
        shown = on and not (scope == TOGGLE_SCOPE_ART and toggle_id in self._no_art_ids())
        return [
            {"type": "toggle", "scope": scope, "id": toggle_id, "on": shown, "updated_at": now}
        ]

    def _set_diet(self, edit: dict, now: str) -> list[dict[str, Any]]:
        _check_keys(edit, {"op", "value"})
        value = edit.get("value")
        if not isinstance(value, str) or value not in DIET_OPTIONS:
            raise vol.Invalid("invalid_diet")
        self._diet = {"value": value, "updated_at": now}
        return [{"type": "diet", "value": value, "updated_at": now}]

    # ------------------------------------------------------------------ catalogue

    async def async_publish_catalogue(self, items: list[dict]) -> int:
        """Replace the festival/holiday catalogue. Toggles are kept, even for dropped ids.

        Raises vol.Invalid (nothing changes) on any bad item.
        """
        if not isinstance(items, list):
            raise vol.Invalid("invalid_catalogue")
        if len(items) > MAX_CATALOGUE:
            raise vol.Invalid("too_many_items")
        clean = [validate_catalogue_item(item) for item in items]
        if len({item["id"] for item in clean}) != len(clean):
            raise vol.Invalid("duplicate_id")
        if clean == self._catalogue:
            return self._revision
        self._catalogue = clean
        _LOGGER.debug("Catalogue published: %d items", len(clean))
        return self._commit([{"type": "catalogue", "items": clean}])

    # ------------------------------------------------------------------ devices

    async def async_register(
        self,
        device_id: str,
        kind: str,
        app_version: str | None,
        user_id: str | None = None,
    ) -> Device:
        """Create a device with default settings and name, or record a heartbeat.

        A device id is bound to the first `user_id` that registers it; another
        user raises KioskStoreError("unauthorized") and changes nothing. A
        device saved before bindings existed is claimed by the next user that
        registers it. `user_id=None` skips binding (internal callers only: the
        WebSocket API always passes the caller).

        A known device with an unchanged version only moves `last_seen`: that is
        saved but is not a new revision, so reconnects never flood subscribers
        or the change log. A new device, a changed version or a claim is one
        revision. A None version never overwrites a known one.
        """
        validate_uuid4(device_id)
        validate_device_kind(kind)
        app_version = validate_app_version(app_version)
        now = self._now()
        existing = self._devices.get(device_id)
        if existing is not None:
            if (
                user_id is not None
                and existing.owner_user_id is not None
                and existing.owner_user_id != user_id
            ):
                raise KioskStoreError("unauthorized")
            if existing.kind != kind:
                raise KioskStoreError("device_kind_mismatch")
            claim = user_id is not None and existing.owner_user_id is None
            version_changed = app_version is not None and app_version != existing.app_version
            if not claim and not version_changed:
                device = replace(existing, last_seen=now)
                self._devices[device_id] = device
                self._schedule_save()
                return device
            device = replace(
                existing,
                last_seen=now,
                app_version=app_version if version_changed else existing.app_version,
                owner_user_id=existing.owner_user_id if not claim else user_id,
            )
        else:
            if len(self._devices) >= MAX_DEVICES:
                raise KioskStoreError("too_many_devices")
            device = Device(
                device_id=device_id,
                kind=kind,
                name=self._free_name(kind),
                settings=default_settings(kind),
                last_seen=now,
                app_version=app_version,
                owner_user_id=user_id,
                registered_at=now,
            )
            _LOGGER.debug("Registered new %s device %s", kind, device_id)
        self._devices[device_id] = device
        self._commit([{"type": "device", "device": device.as_dict()}])
        return device

    def _free_name(self, kind: str) -> str:
        base = DEFAULT_DEVICE_NAMES[kind]
        taken = {d.name.casefold() for d in self._devices.values()}
        name, counter = base, 1
        while name.casefold() in taken:
            counter += 1
            name = f"{base} {counter}"
        return name

    def get_device(self, device_id: str) -> Device | None:
        """One device, or None if unknown."""
        return self._devices.get(device_id)

    def _device(self, device_id: str) -> Device:
        device = self._devices.get(device_id)
        if device is None:
            raise KioskStoreError("unknown_device")
        return device

    async def async_set_device_settings(self, device_id: str, partial: dict) -> int:
        """Change some of one device's settings. Bad keys or values raise vol.Invalid."""
        device = self._device(device_id)
        clean = validate_settings(device.kind, partial)
        if not clean:
            return self._revision
        updated = replace(device, settings={**device.settings, **clean})
        self._devices[device_id] = updated
        return self._commit([{"type": "device", "device": updated.as_dict()}])

    async def async_set_device_settings_if_unset(
        self, device_id: str, partial: dict
    ) -> tuple[int, bool]:
        """Like async_set_device_settings, but a key that already has a stored value is skipped.

        Returns (revision, applied): applied is False when nothing was written
        because every key was already stored. Bad keys or values raise vol.Invalid.
        """
        device = self._device(device_id)
        clean = validate_settings(device.kind, partial)
        fresh = {k: v for k, v in clean.items() if k not in device.settings}
        if not fresh:
            return self._revision, False
        return await self.async_set_device_settings(device_id, fresh), True

    async def async_set_device_details(self, device_id: str, details: dict) -> int:
        """Record what a display reports about itself (manufacturer, model, os, os_api).

        Invalid values are dropped, never refused. Valid ones replace the stored
        value of the same key; keys not sent keep their stored value. Unchanged
        details are not a new revision.
        """
        device = self._device(device_id)
        merged = {**device.details, **clean_device_details(details)}
        if merged == dict(device.details):
            return self._revision
        updated = replace(device, details=merged)
        self._devices[device_id] = updated
        return self._commit([{"type": "device", "device": updated.as_dict()}])

    async def async_rename_device(self, device_id: str, name: str) -> int:
        """Rename a device (1-40 characters)."""
        device = self._device(device_id)
        name = validate_device_name(name)
        updated = replace(device, name=name)
        self._devices[device_id] = updated
        return self._commit([{"type": "device", "device": updated.as_dict()}])

    async def async_remove_device(self, device_id: str) -> int:
        """Forget a device and revoke its paired TV token, if any."""
        return self.forget_device(device_id)

    @callback
    def forget_device(self, device_id: str) -> int:
        """Forget a device and revoke its paired TV token, if any (sync form)."""
        self._device(device_id)
        del self._devices[device_id]
        self.revoke_paired_token(device_id)
        _LOGGER.debug("Removed device %s", device_id)
        revision = self._commit([{"type": "device_removed", "device_id": device_id}])
        self.announcements.device_removed(device_id)
        return revision

    # ------------------------------------------------------------------ paired TVs

    def paired_token_id(self, device_id: str) -> str | None:
        """The refresh token id minted for this paired TV, or None."""
        return self._paired_tokens.get(device_id)

    @callback
    def set_paired_token(self, device_id: str, refresh_token_id: str) -> None:
        """Remember the refresh token id minted for a paired TV."""
        self._paired_tokens[device_id] = refresh_token_id
        self._schedule_save()

    @callback
    def revoke_paired_token(self, device_id: str, only_id: str | None = None) -> bool:
        """Revoke and forget a TV's paired refresh token. True if one was known.

        With `only_id`, act only when the stored id is that one (so a newer
        pairing's token is never touched).
        """
        token_id = self._paired_tokens.get(device_id)
        if token_id is None or (only_id is not None and token_id != only_id):
            return False
        del self._paired_tokens[device_id]
        self._schedule_save()
        refresh = self.hass.auth.async_get_refresh_token(token_id)
        if refresh is not None:
            self.hass.auth.async_remove_refresh_token(refresh)
        _LOGGER.debug("Revoked a paired TV token")
        return True

    async def async_add_paired_device(self, device_id: str, name: str, user_id: str) -> Device:
        """Create or update a paired TV, named and bound to the TV user.

        Raises vol.Invalid for a bad id or name, KioskStoreError
        `device_kind_mismatch` when the id is a kiosk and `too_many_devices`
        when a new device would pass the limit.
        """
        self.check_paired_device(device_id)
        name = validate_device_name(name)
        now = self._now()
        existing = self._devices.get(device_id)
        if existing is not None:
            device = replace(existing, name=name, owner_user_id=user_id, last_seen=now)
        else:
            device = Device(
                device_id=device_id,
                kind=DEVICE_KIND_TV,
                name=name,
                settings=default_settings(DEVICE_KIND_TV),
                last_seen=now,
                app_version=None,
                owner_user_id=user_id,
                registered_at=now,
            )
            _LOGGER.debug("Paired new tv device %s", device_id)
        self._devices[device_id] = device
        self._commit([{"type": "device", "device": device.as_dict()}])
        return device

    def check_paired_device(self, device_id: str) -> None:
        """Raise unless `device_id` could be added or updated as a paired TV."""
        validate_uuid4(device_id)
        existing = self._devices.get(device_id)
        if existing is None:
            if len(self._devices) >= MAX_DEVICES:
                raise KioskStoreError("too_many_devices")
        elif existing.kind != DEVICE_KIND_TV:
            raise KioskStoreError("device_kind_mismatch")

    # ------------------------------------------------------------------ tombstones

    @callback
    def async_start_daily_purge(self) -> None:
        """Purge expired tombstones once a day until async_shutdown."""
        if self._cancel_purge is None:
            self._cancel_purge = async_track_time_interval(
                self.hass, self.purge_tombstones, PURGE_INTERVAL
            )

    async def async_shutdown(self) -> None:
        """Stop the daily purge and write any pending change now.

        Flushing here means an unload followed by a reload never reads stale
        data. Safe to call more than once.
        """
        if self._cancel_purge is not None:
            self._cancel_purge()
            self._cancel_purge = None
        self.announcements.shutdown()
        if self._dirty:
            # async_save also cancels the pending delayed write.
            await self._store.async_save(self._data_to_save())

    @callback
    def purge_tombstones(self, now: datetime) -> int:
        """Drop tombstones older than 30 days. Not a client-visible change: no new revision."""
        cutoff = now - TOMBSTONE_TTL
        expired = [
            date_id
            for date_id, item in self._dates.items()
            if item.deleted and _parse(item.updated_at) < cutoff
        ]
        for date_id in expired:
            del self._dates[date_id]
        if expired:
            _LOGGER.debug("Purged %d tombstones", len(expired))
            self._schedule_save()
        return len(expired)


def _parse(value: str) -> datetime:
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise ValueError("stored updated_at is not an ISO 8601 time")
    return parsed
