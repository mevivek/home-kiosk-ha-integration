"""Text entity for the per-TV weather entity id."""

from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    DEVICE_KIND_TV,
    DOMAIN,
    SETTING_WEATHER_ENTITY,
    WEATHER_ENTITY_MAX,
    WEATHER_ENTITY_PATTERN,
)
from .entity import KioskDeviceEntity
from .store import KioskStore


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a weather entity text for each TV."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()
    initial_done = False

    def _sync() -> list[TextEntity]:
        added: list[TextEntity] = []
        tv_ids = {d.device_id for d in store.devices if d.kind == DEVICE_KIND_TV}
        known.intersection_update(tv_ids)
        for device_id in tv_ids - known:
            known.add(device_id)
            added.append(DeviceWeatherEntityText(entry, store, device_id))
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


class DeviceWeatherEntityText(KioskDeviceEntity, TextEntity):
    """The Home Assistant weather entity a TV shows. Empty means no weather."""

    _attr_translation_key = "weather_entity"
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = WEATHER_ENTITY_MAX
    # Home Assistant checks this on set and on state; empty (no weather) must pass.
    _attr_pattern = f"^$|{WEATHER_ENTITY_PATTERN}"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_{SETTING_WEATHER_ENTITY}"

    @property
    def native_value(self) -> str | None:
        device = self._device
        if device is None:
            return None
        value = device.settings.get(SETTING_WEATHER_ENTITY)
        return value if isinstance(value, str) else None

    async def async_set_value(self, value: str) -> None:
        # The store validates the value and raises vol.Invalid for a bad one.
        await self._apply_setting(SETTING_WEATHER_ENTITY, value)
