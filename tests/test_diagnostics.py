"""Diagnostics carry counts and versions only."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kitchen_kiosk.const import API_VERSION, DOMAIN
from custom_components.kitchen_kiosk.diagnostics import async_get_config_entry_diagnostics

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
    await store.async_register(new_id(), "kiosk", "1.0.0")

    out = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(out, default=str)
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


async def test_diagnostics_when_not_loaded(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={})
    entry.add_to_hass(hass)
    out = await async_get_config_entry_diagnostics(hass, entry)
    assert out == {"api_version": API_VERSION, "loaded": False}
