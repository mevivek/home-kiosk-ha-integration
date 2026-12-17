"""Select entities for shared diet, kiosk photo interval / mic corner, TV background style and device clock style."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    BACKGROUND_STYLES,
    CLOCK_STYLES,
    DEVICE_KIND_KIOSK,
    DEVICE_KIND_TV,
    DIET_OPTIONS,
    DIET_UNIQUE_ID,
    DOMAIN,
    MIC_CORNERS,
    OP_SET_DIET,
    PHOTO_INTERVALS,
    SETTING_BACKGROUND_STYLE,
    SETTING_CLOCK_STYLE,
    SETTING_MIC_CORNER,
    SETTING_PHOTO_INTERVAL,
)
from .entity import KioskDeviceEntity, KioskHubEntity
from .store import KioskStore


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the shared diet select and per-device selects."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    known_intervals: set[str] = set()
    known_styles: set[str] = set()
    known_corners: set[str] = set()
    known_clocks: set[str] = set()
    initial_done = False

    def _sync() -> list[SelectEntity]:
        added: list[SelectEntity] = []
        known_intervals.intersection_update(
            {d.device_id for d in store.devices if d.kind == DEVICE_KIND_KIOSK}
        )
        known_styles.intersection_update(
            {d.device_id for d in store.devices if d.kind == DEVICE_KIND_TV}
        )
        known_corners.intersection_update(
            {d.device_id for d in store.devices if d.kind == DEVICE_KIND_KIOSK}
        )
        known_clocks.intersection_update({d.device_id for d in store.devices})
        for device in store.devices:
            if device.device_id not in known_clocks:
                known_clocks.add(device.device_id)
                added.append(DeviceClockStyleSelect(entry, store, device.device_id))
            if device.kind == DEVICE_KIND_TV:
                if device.device_id not in known_styles:
                    known_styles.add(device.device_id)
                    added.append(DeviceBackgroundStyleSelect(entry, store, device.device_id))
                continue
            if device.device_id not in known_intervals:
                known_intervals.add(device.device_id)
                added.append(DevicePhotoIntervalSelect(entry, store, device.device_id))
            if device.device_id not in known_corners:
                known_corners.add(device.device_id)
                added.append(DeviceMicCornerSelect(entry, store, device.device_id))
        return added

    initial: list[SelectEntity] = [DietSelect(entry, store), *_sync()]
    initial_done = True
    async_add_entities(initial)

    @callback
    def _on_store_change() -> None:
        if not initial_done:
            return
        if new_entities := _sync():
            async_add_entities(new_entities)

    entry.async_on_unload(store.async_add_listener(_on_store_change))


class DietSelect(KioskHubEntity, SelectEntity):
    """Shared household dietary preference."""

    _attr_translation_key = "diet"

    def __init__(self, entry: ConfigEntry, store: KioskStore) -> None:
        super().__init__(entry, store)
        self._attr_unique_id = DIET_UNIQUE_ID
        self.entity_id = f"select.{DIET_UNIQUE_ID}"
        self._attr_options = list(DIET_OPTIONS)

    @property
    def current_option(self) -> str:
        return self._store.diet_value

    async def async_select_option(self, option: str) -> None:
        await self._store.async_apply(
            [{"op": OP_SET_DIET, "value": option}],
            self._context_user_id(),
        )


class DeviceBackgroundStyleSelect(KioskDeviceEntity, SelectEntity):
    """Per-TV screensaver background style."""

    _attr_translation_key = "background_style"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_background_style"
        self._attr_options = [opt.lower() for opt in BACKGROUND_STYLES]

    @property
    def current_option(self) -> str | None:
        device = self._device
        if device is None:
            return None
        value = device.settings.get(SETTING_BACKGROUND_STYLE)
        return value.lower() if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        await self._apply_setting(SETTING_BACKGROUND_STYLE, option.upper())


class DeviceClockStyleSelect(KioskDeviceEntity, SelectEntity):
    """Per-device (kiosk or TV) clock look."""

    _attr_translation_key = "clock_style"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_clock_style"
        self._attr_options = [opt.lower() for opt in CLOCK_STYLES]

    @property
    def current_option(self) -> str | None:
        device = self._device
        if device is None:
            return None
        value = device.settings.get(SETTING_CLOCK_STYLE)
        return value.lower() if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        await self._apply_setting(SETTING_CLOCK_STYLE, option.upper())


class DevicePhotoIntervalSelect(KioskDeviceEntity, SelectEntity):
    """Per-kiosk wallpaper/backdrop change interval."""

    _attr_translation_key = "photo_interval"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_photo_interval"
        self._attr_options = [opt.lower() for opt in PHOTO_INTERVALS]

    @property
    def current_option(self) -> str | None:
        device = self._device
        if device is None:
            return None
        value = device.settings.get(SETTING_PHOTO_INTERVAL)
        return value.lower() if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        await self._apply_setting(SETTING_PHOTO_INTERVAL, option.upper())


class DeviceMicCornerSelect(KioskDeviceEntity, SelectEntity):
    """Per-kiosk Home mic corner."""

    _attr_translation_key = "mic_corner"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_mic_corner"
        self._attr_options = [opt.lower() for opt in MIC_CORNERS]

    @property
    def current_option(self) -> str | None:
        device = self._device
        if device is None:
            return None
        value = device.settings.get(SETTING_MIC_CORNER)
        return value.lower() if isinstance(value, str) else None

    async def async_select_option(self, option: str) -> None:
        await self._apply_setting(SETTING_MIC_CORNER, option.upper())
