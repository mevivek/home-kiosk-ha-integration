"""The family-dates calendar.

Every family date is an all-day, yearly event. Edits made in Home Assistant's
Calendar screen (its websocket commands) carry no user to this entity, so
they are NOT checked against the writer list: any Home Assistant user may
make them. The decision is deliberate and documented in the README. Nothing
here reads `self._context`. The services in `services.py` are the checked path.

Errors never repeat a name, date or rrule. Never log names or dates.
"""

from __future__ import annotations

import calendar as pycalendar
from datetime import date, datetime, timedelta
import logging
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.components.calendar import (
    CalendarEntity,
    CalendarEntityFeature,
    CalendarEvent,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CALENDAR_UI_USER, CALENDAR_UNIQUE_ID, DOMAIN
from .entity import KioskHubEntity
from .models import FamilyDate
from .store import KioskStore

_LOGGER = logging.getLogger(__name__)

_KIND_WORDS = (
    ("birthday", "birthday"),
    ("जन्मदिन", "birthday"),
    ("anniversary", "anniversary"),
    ("सालगिरह", "anniversary"),
)
_DESCRIPTIONS = {"birthday": "Birthday", "anniversary": "Anniversary"}
_YEARLY = "FREQ=YEARLY"


def kind_from_description(description: str | None) -> str:
    """A description starting with a kind word sets the kind; otherwise `other`."""
    text = (description or "").strip().casefold()
    for word, kind in _KIND_WORDS:
        if text.startswith(word):
            return kind
    return "other"


def _occurrence(item: FamilyDate, year: int) -> date:
    """The day this date falls on in `year`: 29 Feb becomes 28 Feb in a non-leap year."""
    if item.month == 2 and item.day == 29 and not pycalendar.isleap(year):
        return date(year, 2, 28)
    return date(year, item.month, item.day)


def _event(item: FamilyDate, day: date) -> CalendarEvent:
    return CalendarEvent(
        start=day,
        end=day + timedelta(days=1),
        summary=item.name,
        description=_DESCRIPTIONS.get(item.kind, ""),
        uid=item.id,
        recurrence_id=day.isoformat(),
        rrule=_YEARLY,
    )


def _fields_from_event(event: dict[str, Any]) -> tuple[str, str | None, date]:
    """name, kind and start day from a calendar event; refuse what a family date cannot be.

    The kind is None when the event carries no description at all.
    """
    start = event.get("dtstart")
    if not isinstance(start, date) or isinstance(start, datetime):
        raise HomeAssistantError("Family dates must be all-day events.")
    rrule = event.get("rrule")
    if rrule is not None and str(rrule).strip().upper().removeprefix("RRULE:") != _YEARLY:
        raise HomeAssistantError("Family dates repeat yearly only.")
    description = event.get("description")
    kind = None if description is None else kind_from_description(description)
    return event.get("summary") or "", kind, start


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the family-dates calendar."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([FamilyDatesCalendar(entry, store)])


class FamilyDatesCalendar(KioskHubEntity, CalendarEntity):
    """Birthdays, anniversaries and other yearly dates."""

    _attr_translation_key = "family_dates"
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
    )

    def __init__(self, entry: ConfigEntry, store: KioskStore) -> None:
        super().__init__(entry, store)
        self._attr_unique_id = CALENDAR_UNIQUE_ID
        # Fixed so the id is `calendar.kitchen_kiosk_family_dates`, not prefixed
        # with the hub device name.
        self.entity_id = f"calendar.{CALENDAR_UNIQUE_ID}"

    @property
    def event(self) -> CalendarEvent | None:
        """The next occurrence (today counts)."""
        today = dt_util.now().date()
        best: tuple[date, FamilyDate] | None = None
        for item in self._store.family_dates:
            if item.deleted:
                continue
            first_year = max(today.year, item.year or 0)
            for year in (first_year, first_year + 1):
                day = _occurrence(item, year)
                if day >= today:
                    if best is None or day < best[0]:
                        best = (day, item)
                    break
        return _event(best[1], best[0]) if best else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Every occurrence that starts within the range."""
        first, last = start_date.date(), end_date.date()
        events: list[CalendarEvent] = []
        for item in self._store.family_dates:
            if item.deleted:
                continue
            for year in range(first.year, last.year + 1):
                if item.year is not None and year < item.year:
                    continue
                day = _occurrence(item, year)
                if first <= day < last or (first == last == day):
                    events.append(_event(item, day))
        events.sort(key=lambda e: (e.start, e.summary))
        return events

    async def _apply(self, edit: dict[str, Any]) -> None:
        # Fixed attribution: this path has no user (see the module docstring).
        try:
            result = await self._store.async_apply([edit], CALENDAR_UI_USER)
        except vol.Invalid as err:
            raise HomeAssistantError(f"Could not save the family date ({err.error_message}).") from None
        if result.rejected:
            raise HomeAssistantError(
                f"Could not save the family date ({result.rejected[0]['reason']})."
            )

    def _live(self, uid: str) -> FamilyDate:
        for item in self._store.family_dates:
            if item.id == uid and not item.deleted:
                return item
        raise HomeAssistantError("That family date no longer exists.")

    async def async_create_event(self, **kwargs: Any) -> None:
        """Create a family date from an all-day yearly event."""
        name, kind, start = _fields_from_event(kwargs)
        await self._apply(
            {
                "op": "upsert_date",
                "date": {
                    "id": str(uuid.uuid4()),
                    "name": name,
                    "kind": kind or "other",
                    "month": start.month,
                    "day": start.day,
                    "year": None,
                },
            }
        )

    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Update the whole date. `recurrence_id` and `recurrence_range` are ignored."""
        existing = self._live(uid)
        name, kind, start = _fields_from_event(event)
        # The UI sends the day of the occurrence it showed (any year, and 28 Feb
        # for a 29 Feb date in a non-leap year). Only a day that differs from
        # that occurrence is a real move; the stored year is never replaced.
        if start == _occurrence(existing, start.year):
            month, day = existing.month, existing.day
        else:
            month, day = start.month, start.day
        await self._apply(
            {
                "op": "upsert_date",
                "date": {
                    "id": existing.id,
                    "name": name,
                    "kind": kind or existing.kind,
                    "month": month,
                    "day": day,
                    "year": existing.year,
                },
            }
        )

    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        """Delete the whole date (a tombstone). Recurrence fields are ignored."""
        existing = self._live(uid)
        await self._apply({"op": "delete_date", "id": existing.id})
