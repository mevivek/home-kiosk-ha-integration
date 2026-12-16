"""Diagnostics: counts and versions only. No names, dates or user ids."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import API_VERSION, CONF_WRITER_USER_IDS, DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    store = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if store is None:
        return {"api_version": API_VERSION, "loaded": False}
    snap = store.snapshot()
    dates = store.family_dates
    return {
        "api_version": API_VERSION,
        "loaded": True,
        "revision": store.revision,
        "writer_count": len(entry.options.get(CONF_WRITER_USER_IDS, [])),
        "counts": {
            "family_dates": sum(1 for d in dates if not d.deleted),
            "family_date_tombstones": sum(1 for d in dates if d.deleted),
            "catalogue": len(snap["catalogue"]),
            "devices": len(store.devices),
            "refused_edits": sum(store.rejection_counts.values()),
        },
    }
