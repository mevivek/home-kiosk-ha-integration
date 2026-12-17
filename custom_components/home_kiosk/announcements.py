"""Announcements: short messages from Home Assistant to the displays.

An announcement has plain text (1-200 characters), its targets (`"all"` or a
list of device ids), whether to speak it, when it was made and when it expires
(or None: until cancelled). Who made it is kept here only, never sent out.

Announcements live beside the shared data but outside its revisions: they are
not family data, so they never touch the revision, the change log or the
epoch. Displays get them through `snapshot` and `subscribe` when they pass
their `device_id`. A display may dismiss one for itself only.

The text is never logged.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
import logging
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import ANNOUNCE_TARGETS_ALL, MAX_ANNOUNCEMENTS
from .models import (
    clean_announcement_text,
    validate_announce_duration,
    validate_announce_targets,
    validate_uuid4,
)

_LOGGER = logging.getLogger(__name__)


class AnnouncementError(Exception):
    """A refused announcement action; `code` is a fixed short code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _parse(iso: Any) -> datetime | None:
    """An aware datetime from ISO text, or None (bad text, bad date or no timezone)."""
    if not isinstance(iso, str):
        return None
    try:
        parsed = dt_util.parse_datetime(iso)
    except (ValueError, OverflowError):
        return None
    if parsed is None or parsed.tzinfo is None:
        return None
    return parsed


class AnnouncementBoard:
    """The active announcements, with expiry and per-display dismissals."""

    def __init__(self, hass: HomeAssistant, on_change: Callable[[], None]) -> None:
        self.hass = hass
        # Called after any change so the owner can save.
        self._on_change = on_change
        self._items: dict[str, dict[str, Any]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._cancel_timer: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------------ storage

    def load(self, saved: Any, known_devices: Iterable[str]) -> None:
        """Take saved announcements, skipping malformed or expired ones.

        Never raises: a damaged entry is dropped, not allowed to stop the
        integration loading. Targets and dismissals of displays that are no
        longer registered are dropped (an announcement left with no target
        ends), and at most the 20 newest are kept.
        """
        self._items = {}
        known = set(known_devices)
        now = dt_util.utcnow()
        kept: list[dict[str, Any]] = []
        for raw in saved if isinstance(saved, list) else []:
            try:
                item = self._from_saved(raw)
            except Exception:  # noqa: BLE001 - a damaged entry must never stop setup
                item = None
            if item is None or self._expired(item, now):
                continue
            item["dismissed_by"] = [d for d in item["dismissed_by"] if d in known]
            if item["targets"] != ANNOUNCE_TARGETS_ALL:
                item["targets"] = [d for d in item["targets"] if d in known]
                if not item["targets"]:
                    continue
            kept.append(item)
        kept.sort(key=lambda item: item["created_at"])
        for item in kept[-MAX_ANNOUNCEMENTS:]:
            self._items[item["id"]] = item

    @staticmethod
    def _from_saved(raw: Any) -> dict[str, Any] | None:
        if not isinstance(raw, dict):
            return None
        dismissed = raw.get("dismissed_by", [])
        if not isinstance(dismissed, list) or _parse(raw.get("created_at")) is None:
            return None
        try:
            item = {
                "id": validate_uuid4(raw.get("id")),
                "text": clean_announcement_text(raw.get("text")),
                "targets": validate_announce_targets(raw.get("targets")),
                "speak": raw.get("speak") is True,
                "created_at": raw["created_at"],
                "expires_at": raw.get("expires_at"),
                "created_by": raw.get("created_by") if isinstance(raw.get("created_by"), str) else None,
                "dismissed_by": list(dict.fromkeys(d for d in dismissed if isinstance(d, str))),
            }
        except (vol.Invalid, KeyError, TypeError, ValueError):
            return None
        if item["expires_at"] is not None and _parse(item["expires_at"]) is None:
            return None
        return item

    def dump(self) -> list[dict[str, Any]]:
        """Announcements to save (expired ones dropped)."""
        now = dt_util.utcnow()
        return [dict(item) for item in self._items.values() if not self._expired(item, now)]

    # ------------------------------------------------------------------ reading

    @staticmethod
    def _expired(item: dict[str, Any], now: datetime) -> bool:
        expires = _parse(item["expires_at"])
        return expires is not None and expires <= now

    def _active(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        items = [item for item in self._items.values() if not self._expired(item, now)]
        return sorted(items, key=lambda item: item["created_at"])

    @staticmethod
    def _targets(item: dict[str, Any], device_id: str) -> bool:
        targets = item["targets"]
        return targets == ANNOUNCE_TARGETS_ALL or device_id in targets

    def for_device(self, device_id: str) -> list[dict[str, Any]]:
        """What a display shows: active, aimed at it, and not dismissed by it."""
        return [
            {
                "id": item["id"],
                "text": item["text"],
                "speak": item["speak"],
                "created_at": item["created_at"],
                "expires_at": item["expires_at"],
            }
            for item in self._active()
            if self._targets(item, device_id) and device_id not in item["dismissed_by"]
        ]

    def overview(self) -> list[dict[str, Any]]:
        """Every active announcement for the panel; who made it stays private."""
        return [
            {
                "id": item["id"],
                "text": item["text"],
                "targets": item["targets"] if item["targets"] == ANNOUNCE_TARGETS_ALL else list(item["targets"]),
                "speak": item["speak"],
                "created_at": item["created_at"],
                "expires_at": item["expires_at"],
                "dismissed_by": list(item["dismissed_by"]),
            }
            for item in self._active()
        ]

    @property
    def active_count(self) -> int:
        """How many announcements are active (for diagnostics)."""
        return len(self._active())

    # ------------------------------------------------------------------ changes

    def announce(
        self,
        text: Any,
        targets: Any,
        speak: Any,
        duration_s: Any,
        *,
        user_id: str | None,
        known_devices: Iterable[str],
    ) -> str:
        """Add an announcement; returns its id.

        Raises vol.Invalid for bad text, targets, speak or duration,
        AnnouncementError("unknown_device") when a target is not registered and
        AnnouncementError("too_many_announcements") past the limit.
        """
        clean_text = clean_announcement_text(text)
        clean_targets = validate_announce_targets(targets)
        if not isinstance(speak, bool):
            raise vol.Invalid("invalid_speak")
        duration = validate_announce_duration(duration_s)
        if clean_targets != ANNOUNCE_TARGETS_ALL:
            known = set(known_devices)
            if any(device_id not in known for device_id in clean_targets):
                raise AnnouncementError("unknown_device")
        if len(self._active()) >= MAX_ANNOUNCEMENTS:
            raise AnnouncementError("too_many_announcements")
        now = dt_util.utcnow()
        announcement_id = str(uuid.uuid4())
        self._items[announcement_id] = {
            "id": announcement_id,
            "text": clean_text,
            "targets": clean_targets,
            "speak": speak,
            "created_at": now.isoformat(),
            "expires_at": None if duration is None else (now + timedelta(seconds=duration)).isoformat(),
            "created_by": user_id,
            "dismissed_by": [],
        }
        _LOGGER.debug("Announcement %s added", announcement_id)
        self._changed()
        return announcement_id

    def cancel(self, announcement_id: Any) -> None:
        """End an announcement now. AnnouncementError("not_found") if it is not active."""
        item = self._get(announcement_id)
        del self._items[item["id"]]
        _LOGGER.debug("Announcement %s cancelled", item["id"])
        self._changed()

    def dismiss(self, device_id: str, announcement_id: Any) -> None:
        """Hide an announcement on one display. Not aimed at it: AnnouncementError("not_found")."""
        item = self._get(announcement_id)
        if not self._targets(item, device_id):
            raise AnnouncementError("not_found")
        if device_id in item["dismissed_by"]:
            return
        item["dismissed_by"].append(device_id)
        self._changed()

    @callback
    def device_removed(self, device_id: str) -> None:
        """Forget a removed display: drop it from targets and dismissals.

        An announcement left with no target ends.
        """
        changed = False
        for item in list(self._items.values()):
            if device_id in item["dismissed_by"]:
                item["dismissed_by"].remove(device_id)
                changed = True
            if item["targets"] != ANNOUNCE_TARGETS_ALL and device_id in item["targets"]:
                item["targets"].remove(device_id)
                changed = True
                if not item["targets"]:
                    del self._items[item["id"]]
        if changed:
            self._changed()

    def _get(self, announcement_id: Any) -> dict[str, Any]:
        if not isinstance(announcement_id, str):
            raise vol.Invalid("invalid_id")
        item = self._items.get(announcement_id)
        if item is None or self._expired(item, dt_util.utcnow()):
            raise AnnouncementError("not_found")
        return item

    # ------------------------------------------------------------------ listeners and expiry

    @callback
    def add_listener(self, cb: Callable[[], None]) -> CALLBACK_TYPE:
        """Call `cb()` whenever the announcements change or one expires."""
        self._listeners.append(cb)

        @callback
        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    @callback
    def _changed(self) -> None:
        self._on_change()
        self.schedule_expiry()
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:
                _LOGGER.exception("Home Kiosk announcement listener failed")

    @callback
    def schedule_expiry(self) -> None:
        """Wake at the next expiry, so displays drop the announcement on time."""
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None
        now = dt_util.utcnow()
        upcoming = [
            expires
            for item in self._items.values()
            if (expires := _parse(item["expires_at"])) is not None and expires > now
        ]
        if upcoming:
            self._cancel_timer = async_track_point_in_utc_time(
                self.hass, self._on_expiry, min(upcoming)
            )

    @callback
    def _on_expiry(self, _now: datetime) -> None:
        self._cancel_timer = None
        now = dt_util.utcnow()
        for item_id in [i for i, item in self._items.items() if self._expired(item, now)]:
            del self._items[item_id]
        self._changed()

    @callback
    def shutdown(self) -> None:
        """Stop the expiry timer."""
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None
