"""The Kitchen Kiosk integration.

For now this only loads the shared store into `hass.data[DOMAIN][entry_id]` and purges
expired tombstones once a day. WebSocket commands, entities and the panel
come in later changes.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .store import KioskStore


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load the store and start the daily tombstone purge."""
    store = KioskStore(hass)
    await store.async_load()
    store.async_start_daily_purge()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = store
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop the purge timer, flush any pending save and drop the store."""
    domain_data = hass.data.get(DOMAIN, {})
    store: KioskStore | None = domain_data.pop(entry.entry_id, None)
    if store is not None:
        await store.async_shutdown()
    if not domain_data:
        hass.data.pop(DOMAIN, None)
    return True
