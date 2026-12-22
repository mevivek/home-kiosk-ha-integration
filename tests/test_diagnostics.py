"""Diagnostics carry counts and versions only."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_kiosk.const import API_VERSION, DOMAIN
from custom_components.home_kiosk.diagnostics import async_get_config_entry_diagnostics

from .common import date_item, new_id


async def test_diagnostics_has_counts_no_names(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": ["u-1"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    store = hass.data[DOMAIN][entry.entry_id]
    result = await store.async_apply(
        [{"op": "upsert_date", "date": date_item(name="Asha", month=4, day=12, year=1990)}],
        user_id="u-1",
    )
    assert result.rejected == []
    doomed = new_id()
    await store.async_apply(
        [{"op": "upsert_date", "date": date_item(id=doomed, name="Ravi", month=8, day=3)}],
        user_id="u-1",
    )
    result = await store.async_apply([{"op": "delete_date", "id": doomed}], user_id="u-1")
    assert result.rejected == []
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0.0")
    await store.async_rename_device(kiosk_id, "Pantry")
    await store.async_set_device_details(
        kiosk_id, {"manufacturer": "Acme", "model": "Tab 10", "os": "Android 16", "os_api": 36}
    )

    store.announcements.announce(
        "Dinner at Asha's", "all", False, None, user_id="u-1", known_devices=[]
    )
    out = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(out, default=str)
    assert out["counts"]["announcements"] == 1
    assert out["counts"]["open_invites"] == 0
    assert "Dinner" not in text
    assert "Asha" not in text
    assert "1990" not in text
    assert "04-12" not in text
    assert "u-1" not in text
    assert out["api_version"] == API_VERSION
    assert out["counts"]["family_dates"] == 1
    assert out["counts"]["family_date_tombstones"] == 1
    assert out["counts"]["devices"] == 1
    assert "Ravi" not in text
    assert out["writer_count"] == 1
    # Device details are included; the device's id and name are not.
    assert out["devices"] == [
        {
            "kind": "kiosk",
            "app_version": "1.0.0",
            "manufacturer": "Acme",
            "model": "Tab 10",
            "os": "Android 16",
            "os_api": 36,
        }
    ]
    assert kiosk_id not in text
    assert "Pantry" not in text


async def test_diagnostics_when_not_loaded(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={})
    entry.add_to_hass(hass)
    out = await async_get_config_entry_diagnostics(hass, entry)
    assert out == {"api_version": API_VERSION, "loaded": False}
