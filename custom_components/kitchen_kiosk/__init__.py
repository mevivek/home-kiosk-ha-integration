"""The Kitchen Kiosk integration.

For now this only loads the shared store into `hass.data[DOMAIN]` and purges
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
    hass.data[DOMAIN] = store
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop the purge timer and drop the store. A pending save still completes."""
    store: KioskStore | None = hass.data.pop(DOMAIN, None)
    if store is not None:
        store.async_shutdown()
    return True
