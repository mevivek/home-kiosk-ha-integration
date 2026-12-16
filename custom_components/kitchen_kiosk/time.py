"""Time entities for per-kiosk night start and night end."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DEVICE_KIND_KIOSK, DOMAIN, SETTING_NIGHT_END, SETTING_NIGHT_START
from .entity import KioskDeviceEntity
from .store import KioskStore

_KEYS = (SETTING_NIGHT_START, SETTING_NIGHT_END)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up night start and night end time entities for each kiosk."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()
    initial_done = False

    def _sync() -> list[TimeEntity]:
        added: list[TimeEntity] = []
        kiosk_ids = {
            d.device_id for d in store.devices if d.kind == DEVICE_KIND_KIOSK
        }
        known.intersection_update(kiosk_ids)
        for device_id in kiosk_ids:
            if device_id not in known:
                known.add(device_id)
                for key in _KEYS:
                    added.append(DeviceNightTimeEntity(entry, store, device_id, key))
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


class DeviceNightTimeEntity(KioskDeviceEntity, TimeEntity):
    """Per-kiosk night window start or end time."""

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str, key: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"kitchen_kiosk_{device_id}_{key}"

    @property
    def native_value(self) -> time | None:
        device = self._device
        if device is None:
            return None
        raw = device.settings.get(self._key)
        if not isinstance(raw, str) or ":" not in raw:
            return None
        hour_s, minute_s = raw.split(":", 1)
        return time(int(hour_s), int(minute_s))

    async def async_set_value(self, value: time) -> None:
        await self._apply_setting(self._key, f"{value.hour:02d}:{value.minute:02d}")
