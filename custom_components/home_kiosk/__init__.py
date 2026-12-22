"""The Home Kiosk integration.

Loads the shared store into `hass.data[DOMAIN][entry_id]`, keeps the HA device
registry in sync with registered kiosks and TVs, purges expired tombstones once
a day and registers the home_kiosk/* WebSocket commands, platforms and
family-date services.
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import (
    CONF_KIOSK_USER_ID,
    CONF_TV_USER_ID,
    DEVICE_KIND_KIOSK,
    DOMAIN,
    KIOSK_USER_NAME,
    PLATFORMS,
    TV_USER_NAME,
)
from .http import async_register_pair_view
from .pairing import DATA_PAIRING, PairingManager
from .panel import async_register_panel, async_unregister_panel
from .services import async_register_services, async_unregister_services
from .store import KioskStore, KioskStoreError
from .websocket import async_end_subscriptions, async_register_commands

_LOGGER = logging.getLogger(__name__)


def _sync_device_registry(
    hass: HomeAssistant, entry: ConfigEntry, store: KioskStore
) -> None:
    """Keep HA device entries in sync with registered kiosks/TVs (create, rename, remove)."""
    dev_reg = dr.async_get(hass)
    current = {device.device_id: device for device in store.devices}
    for device in current.values():
        # What the display reported about itself, else the integration's own labels.
        wanted = {
            "name": device.name,
            "manufacturer": device.details.get("manufacturer") or "Home Kiosk",
            "model": device.details.get("model")
            or ("Kiosk" if device.kind == DEVICE_KIND_KIOSK else "TV"),
            "sw_version": device.app_version,
            "hw_version": device.details.get("os"),
        }
        reg_dev = dev_reg.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, device.device_id)},
            **wanted,
        )
        if any(getattr(reg_dev, key) != value for key, value in wanted.items()):
            dev_reg.async_update_device(reg_dev.id, **wanted)

    hub_identifier = (DOMAIN, entry.entry_id)
    for reg_dev in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
        if hub_identifier in reg_dev.identifiers:
            continue
        device_ids = [ident[1] for ident in reg_dev.identifiers if ident[0] == DOMAIN]
        if device_ids and all(did not in current for did in device_ids):
            dev_reg.async_remove_device(reg_dev.id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the store, sync devices and set up platforms, WebSocket commands and services."""
    store = KioskStore(hass)
    await store.async_load()
    store.async_start_daily_purge()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = store
    _sync_device_registry(hass, entry, store)

    @callback
    def on_store_change() -> None:
        _sync_device_registry(hass, entry, store)

    entry.async_on_unload(store.async_add_listener(on_store_change))
    hass.data.setdefault(DATA_PAIRING, {})[entry.entry_id] = PairingManager(hass, entry, store)
    async_register_pair_view(hass)
    async_register_commands(hass)
    async_register_services(hass)
    await async_register_panel(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """End subscriptions and pairings, stop the purge timer, flush any pending save, drop the store.

    Open pairings and invites are cancelled, and every uncollected TV token
    and unconfirmed redeemed token is revoked before the store's last save.
    Collected and confirmed tokens keep working.
    """
    async_end_subscriptions(hass, entry.entry_id)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    managers = hass.data.get(DATA_PAIRING, {})
    manager: PairingManager | None = managers.pop(entry.entry_id, None)
    if manager is not None:
        await manager.shutdown()
    if not managers:
        hass.data.pop(DATA_PAIRING, None)
    domain_data = hass.data.get(DOMAIN, {})
    store: KioskStore | None = domain_data.pop(entry.entry_id, None)
    if store is not None:
        await store.async_shutdown()
    if not domain_data:
        hass.data.pop(DOMAIN, None)
        async_unregister_services(hass)
        async_unregister_panel(hass)
    return True


async def async_remove_config_entry_device(
    hass: HomeAssistant, config_entry: ConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Allow deleting a registered kiosk or TV from HA (and remove it from the store).

    Removing a paired TV also revokes its token (the store does it).
    """
    if (DOMAIN, config_entry.entry_id) in device_entry.identifiers:
        return False
    store: KioskStore | None = hass.data.get(DOMAIN, {}).get(config_entry.entry_id)
    if store is None:
        return True
    for domain, device_id in device_entry.identifiers:
        if domain == DOMAIN:
            try:
                await store.async_remove_device(device_id)
            except KioskStoreError as err:
                # Already gone from the store; the registry entry may still go.
                _LOGGER.debug("Device removal: store refused (%s)", err.code)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """On removing the integration, delete the TV and kiosk users it created.

    Home Assistant's `async_remove_user` revokes every refresh token of that
    user first, so every paired display loses access. A user id that now names
    anyone else (an admin, a system user, a renamed user) is left alone.
    """
    await _remove_own_user(hass, entry.data.get(CONF_TV_USER_ID), TV_USER_NAME, "TV")
    await _remove_own_user(hass, entry.data.get(CONF_KIOSK_USER_ID), KIOSK_USER_NAME, "kiosk")


async def _remove_own_user(hass: HomeAssistant, user_id: object, name: str, label: str) -> None:
    if not isinstance(user_id, str):
        return
    user = await hass.auth.async_get_user(user_id)
    if user is None:
        return
    if user.is_owner or user.is_admin or user.system_generated or user.name != name:
        _LOGGER.warning(
            "Integration removed: the stored %s user id does not match; user kept", label
        )
        return
    await hass.auth.async_remove_user(user)
    _LOGGER.debug("Integration removed: %s user and its tokens deleted", label)
