"""The Kitchen Kiosk integration.

Loads the shared store into `hass.data[DOMAIN][entry_id]`, purges expired
tombstones once a day and registers the kitchen_kiosk/* WebSocket commands.
Platforms (calendar so far) and the family-date services are set up here.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PLATFORMS
from .services import async_register_services, async_unregister_services
from .store import KioskStore
from .websocket import async_end_subscriptions, async_register_commands


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the store and start the daily tombstone purge."""
    store = KioskStore(hass)
    await store.async_load()
    store.async_start_daily_purge()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = store
    async_register_commands(hass)
    async_register_services(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """End subscriptions, stop the purge timer, flush any pending save and drop the store."""
    async_end_subscriptions(hass, entry.entry_id)
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unloaded:
        return False
    domain_data = hass.data.get(DOMAIN, {})
    store: KioskStore | None = domain_data.pop(entry.entry_id, None)
    if store is not None:
        await store.async_shutdown()
    if not domain_data:
        hass.data.pop(DOMAIN, None)
        async_unregister_services(hass)
    return True
