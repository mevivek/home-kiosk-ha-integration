"""Tests for setting up the integration (store load and daily purge)."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.kitchen_kiosk import async_setup_entry, async_unload_entry
from custom_components.kitchen_kiosk.const import DOMAIN, STORAGE_KEY, STORAGE_VERSION
from custom_components.kitchen_kiosk.store import KioskStore

from .common import date_item, new_id


async def test_setup_loads_store_and_purges_daily(hass, hass_storage, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    live, tomb = new_id(), new_id()
    hass_storage[STORAGE_KEY] = {
        "version": STORAGE_VERSION,
        "minor_version": 1,
        "key": STORAGE_KEY,
        "data": {
            "revision": 7,
            "family_dates": [
                {**date_item(id=live), "updated_at": "2026-12-01T08:00:00+00:00", "deleted": False},
                {
                    **date_item(id=tomb, name="Ravi"),
                    "updated_at": "2026-11-20T08:00:00+00:00",
                    "deleted": True,
                },
            ],
            "catalogue": [],
            "toggles": {},
            "diet": {"value": "jain", "updated_at": "2026-12-01T08:00:00+00:00"},
            "devices": [],
            "rejections": {},
        },
    }

    # The config flow arrives in a later change, so call the entry hooks directly.
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await async_setup_entry(hass, entry)
    await hass.async_block_till_done()

    store = hass.data[DOMAIN]
    assert isinstance(store, KioskStore)
    assert store.revision == 7
    assert store.snapshot()["diet"]["value"] == "jain"
    # 26 days old: kept on load.
    assert {d.id for d in store.family_dates} == {live, tomb}

    # The daily purge drops it once it passes 30 days.
    freezer.tick(timedelta(days=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert {d.id for d in store.family_dates} == {live}

    assert await async_unload_entry(hass, entry)
    assert DOMAIN not in hass.data
