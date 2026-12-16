"""Shared entity bases, hub device info and per-device DeviceInfo."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DEVICE_KIND_KIOSK, DOMAIN, HA_UI_USER, HUB_DEVICE_NAME
from .models import Device
from .store import KioskStore


def hub_device_info(entry: ConfigEntry) -> DeviceInfo:
    """The "Kitchen Kiosk hub" device: one per config entry."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=HUB_DEVICE_NAME,
        manufacturer="Kitchen Kiosk",
        entry_type=DeviceEntryType.SERVICE,
    )


def device_info_for(device: Device) -> DeviceInfo:
    """Device registry info for one registered kiosk or TV."""
    return DeviceInfo(
        identifiers={(DOMAIN, device.device_id)},
        name=device.name,
        manufacturer="Kitchen Kiosk",
        model="Kiosk" if device.kind == DEVICE_KIND_KIOSK else "TV",
        sw_version=device.app_version,
    )


def _device_fallback_info(device_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, device_id)},
        manufacturer="Kitchen Kiosk",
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

    def _context_user_id(self) -> str:
        ctx = self._context
        return ctx.user_id if ctx and ctx.user_id else HA_UI_USER

    @callback
    def _store_changed(self) -> None:
        self.async_write_ha_state()


class KioskDeviceEntity(Entity):
    """An entity belonging to one registered kiosk or TV."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, store: KioskStore, device_id: str) -> None:
        self._entry = entry
        self._store = store
        self._device_id = device_id

    @property
    def _device(self) -> Device | None:
        return self._store.get_device(self._device_id)

    @property
    def available(self) -> bool:
        """True while the device still exists in the store."""
        return self._device is not None

    @property
    def device_info(self) -> DeviceInfo:
        """Current device info from the store."""
        device = self._device
        return device_info_for(device) if device is not None else _device_fallback_info(self._device_id)

    async def async_added_to_hass(self) -> None:
        """Follow store changes until removed."""
        self.async_on_remove(self._store.async_add_listener(self._store_changed))

    async def _apply_setting(self, key: str, value: Any) -> None:
        await self._store.async_set_device_settings(self._device_id, {key: value})

    @callback
    def _store_changed(self) -> None:
        self.async_write_ha_state()
