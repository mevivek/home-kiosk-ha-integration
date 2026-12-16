"""kitchen_kiosk.add/update/delete_family_date.

Unlike the Calendar screen, the services check the caller, taken straight
from the service call (never from an entity): an admin or a listed writer
may call; a call with no user (an automation, set up by an admin) may too;
anyone else is refused with a fixed message. Errors never repeat what was
sent. Never log names or dates.
"""

from __future__ import annotations

import logging
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .auth import is_writer
from .const import (
    DATE_KINDS,
    DOMAIN,
    SERVICE_ADD_DATE,
    SERVICE_DELETE_DATE,
    SERVICE_UPDATE_DATE,
)
from .store import KioskStore

_LOGGER = logging.getLogger(__name__)

_REFUSED = "Only an administrator or a user allowed to edit Kitchen Kiosk can change family dates."
_NOT_SET_UP = "Kitchen Kiosk is not set up."
_INVALID = "The family date is not valid."
_UNKNOWN = "That family date does not exist."

# Loose shapes only: the store validates every field and never echoes a value.
_ADD_SCHEMA = vol.Schema(
    {
        vol.Required("name"): object,
        vol.Required("kind"): object,
        vol.Required("month"): object,
        vol.Required("day"): object,
        vol.Optional("year"): object,
    }
)
_UPDATE_SCHEMA = vol.Schema(
    {
        vol.Required("id"): object,
        vol.Optional("name"): object,
        vol.Optional("kind"): object,
        vol.Optional("month"): object,
        vol.Optional("day"): object,
        vol.Optional("year"): object,
        vol.Optional("clear_year"): object,
    }
)
_DELETE_SCHEMA = vol.Schema({vol.Required("id"): object})


def _loaded(hass: HomeAssistant) -> tuple[ConfigEntry, KioskStore]:
    stores = hass.data.get(DOMAIN, {})
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (store := stores.get(entry.entry_id)) is not None:
            return entry, store
    raise HomeAssistantError(_NOT_SET_UP)


async def _apply(store: KioskStore, edit: dict[str, Any], user_id: str) -> None:
    try:
        result = await store.async_apply([edit], user_id)
    except vol.Invalid:
        raise HomeAssistantError(_INVALID) from None
    if result.rejected:
        raise HomeAssistantError(f"{_INVALID} ({result.rejected[0]['reason']})")


def _num(value: Any) -> Any:
    """The number selector sends floats (4.0): make whole ones ints; leave the rest to the store."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _existing(store: KioskStore, date_id: Any):
    for item in store.family_dates:
        if item.id == date_id and not item.deleted:
            return item
    raise HomeAssistantError(_UNKNOWN)


def async_register_services(hass: HomeAssistant) -> None:
    """Register the three services once; they find the loaded entry per call."""
    if hass.services.has_service(DOMAIN, SERVICE_ADD_DATE):
        return

    async def add(call: ServiceCall) -> ServiceResponse:
        entry, store = _loaded(hass)
        user_id = await _caller(hass, entry, call)
        date_id = str(uuid.uuid4())
        await _apply(
            store,
            {
                "op": "upsert_date",
                "date": {
                    "id": date_id,
                    "name": call.data["name"],
                    "kind": call.data["kind"],
                    "month": _num(call.data["month"]),
                    "day": _num(call.data["day"]),
                    "year": _num(call.data.get("year")),
                },
            },
            user_id,
        )
        return {"id": date_id}

    async def update(call: ServiceCall) -> None:
        entry, store = _loaded(hass)
        user_id = await _caller(hass, entry, call)
        item = _existing(store, call.data["id"])
        clear_year = call.data.get("clear_year", False)
        if clear_year not in (True, False) or (clear_year and call.data.get("year") is not None):
            raise HomeAssistantError(_INVALID)
        merged = {
            "id": item.id,
            "name": call.data.get("name", item.name),
            "kind": call.data.get("kind", item.kind),
            "month": _num(call.data.get("month", item.month)),
            "day": _num(call.data.get("day", item.day)),
            "year": None
            if clear_year
            else (_num(call.data["year"]) if "year" in call.data else item.year),
        }
        await _apply(store, {"op": "upsert_date", "date": merged}, user_id)

    async def delete(call: ServiceCall) -> None:
        entry, store = _loaded(hass)
        user_id = await _caller(hass, entry, call)
        item = _existing(store, call.data["id"])
        await _apply(store, {"op": "delete_date", "id": item.id}, user_id)

    hass.services.async_register(
        DOMAIN, SERVICE_ADD_DATE, add, schema=_ADD_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register(DOMAIN, SERVICE_UPDATE_DATE, update, schema=_UPDATE_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_DELETE_DATE, delete, schema=_DELETE_SCHEMA)


async def _caller(hass: HomeAssistant, entry: ConfigEntry, call: ServiceCall) -> str:
    """Id used for rejection counts; refuses anyone who may not write."""
    user_id = call.context.user_id
    if user_id is None:
        return "automation"
    user = await hass.auth.async_get_user(user_id)
    if not is_writer(entry, user):
        raise HomeAssistantError(_REFUSED)
    return user_id


def async_unregister_services(hass: HomeAssistant) -> None:
    """Remove the services when the last entry unloads."""
    for name in (SERVICE_ADD_DATE, SERVICE_UPDATE_DATE, SERVICE_DELETE_DATE):
        hass.services.async_remove(DOMAIN, name)
