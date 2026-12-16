"""Diagnostics carry counts and versions only."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kitchen_kiosk.const import API_VERSION, DOMAIN
from custom_components.kitchen_kiosk.diagnostics import async_get_config_entry_diagnostics

from .common import date_item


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

    out = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(out, default=str)
    assert "Asha" not in text
    assert "1990" not in text
    assert "04-12" not in text
    assert "u-1" not in text
    assert out["api_version"] == API_VERSION
    assert out["counts"]["family_dates"] == 1
    assert out["counts"]["devices"] == 0
    assert out["writer_count"] == 1
