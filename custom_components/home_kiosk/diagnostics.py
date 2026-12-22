"""Diagnostics: counts, versions and device details only.

No names, dates, device ids, user ids, announcement text, invites or tokens
(open invites are a count).
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import API_VERSION, CONF_WRITER_USER_IDS, DOMAIN
from .pairing import DATA_PAIRING


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    store = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if store is None:
        return {"api_version": API_VERSION, "loaded": False}
    snap = store.snapshot()
    dates = store.family_dates
    manager = hass.data.get(DATA_PAIRING, {}).get(entry.entry_id)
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
            # Counts only: announcement text is never in diagnostics.
            "announcements": store.announcements.active_count,
            # A count only: an invite itself is never in diagnostics.
            "open_invites": manager.open_invites if manager is not None else 0,
        },
        # What each display reported about itself; never its id or name.
        "devices": sorted(
            (
                {
                    "kind": device.kind,
                    "app_version": device.app_version,
                    "manufacturer": device.details.get("manufacturer"),
                    "model": device.details.get("model"),
                    "os": device.details.get("os"),
                    "os_api": device.details.get("os_api"),
                }
                for device in store.devices
            ),
            key=lambda item: (item["kind"], str(item["model"]), str(item["app_version"])),
        ),
    }
