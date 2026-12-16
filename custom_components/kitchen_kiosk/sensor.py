"""Sensor entities for per-device last seen timestamps."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .entity import KioskDeviceEntity
from .store import KioskStore


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a last-seen sensor for every registered kiosk and TV."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()
    initial_done = False

    def _sync() -> list[SensorEntity]:
        added: list[SensorEntity] = []
        current_ids = {d.device_id for d in store.devices}
        known.intersection_update(current_ids)
        for device in store.devices:
            if device.device_id not in known:
                known.add(device.device_id)
                added.append(DeviceLastSeenSensor(entry, store, device.device_id))
        return added

    initial = _sync()
    initial_done = True
    if initial:
        async_add_entities(initial)

    @callback
    def _on_store_change() -> None:
        if not initial_done:
            return
        if new_entities := _sync():
            async_add_entities(new_entities)

    entry.async_on_unload(store.async_add_listener(_on_store_change))


class DeviceLastSeenSensor(KioskDeviceEntity, SensorEntity):
    """When this kiosk or TV last registered or sent a heartbeat.

    Reads directly from `store.devices` (via `store.get_device`) because
    heartbeats do not trigger store listeners.
    """

    _attr_translation_key = "last_seen"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"kitchen_kiosk_{device_id}_last_seen"

    @property
    def native_value(self) -> datetime | None:
        for device in self._store.devices:
            if device.device_id == self._device_id and device.last_seen:
                return dt_util.parse_datetime(device.last_seen)
        return None
