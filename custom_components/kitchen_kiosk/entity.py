"""Shared entity base and the hub device that most entities sit on."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, HUB_DEVICE_NAME
from .store import KioskStore


def hub_device_info(entry: ConfigEntry) -> DeviceInfo:
    """The "Kitchen Kiosk hub" device: one per config entry."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=HUB_DEVICE_NAME,
        manufacturer="Kitchen Kiosk",
        entry_type=DeviceEntryType.SERVICE,
    )


class KioskHubEntity(Entity):
    """An entity on the hub device that refreshes when the store changes."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, store: KioskStore) -> None:
        self._entry = entry
        self._store = store
        self._attr_device_info = hub_device_info(entry)

    async def async_added_to_hass(self) -> None:
        """Follow store changes until removed."""
        self.async_on_remove(self._store.async_add_listener(self._store_changed))

    @callback
    def _store_changed(self) -> None:
        self.async_write_ha_state()
