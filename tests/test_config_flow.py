"""Tests for the config flow, the options flow and entry setup/unload."""

from __future__ import annotations

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_kiosk.const import DOMAIN
from custom_components.home_kiosk.store import KioskStore

WRITERS = "writer_user_ids"


async def _add_user(hass, name, *, system=False, active=True):
    user = await hass.auth.async_create_user(
        name, group_ids=["system-users"], local_only=False
    ) if not system else await hass.auth.async_create_system_user(name)
    if not active:
        await hass.auth.async_update_user(user, is_active=False)
    return user


async def _start(hass):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


def _option_values(result):
    selector = result["data_schema"].schema[WRITERS]
    return [o["value"] for o in selector.config["options"]]


def _default(result):
    key = next(k for k in result["data_schema"].schema if k == WRITERS)
    return key.default()


async def test_single_instance(hass):
    MockConfigEntry(domain=DOMAIN, options={WRITERS: []}).add_to_hass(hass)
    result = await _start(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_default_writer_is_home_kiosk_user(hass):
    await _add_user(hass, "Asha")
    kiosk = await _add_user(hass, "home-kiosk")

    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][WRITERS] == [kiosk.id]


async def test_no_home_kiosk_user_means_empty_default(hass):
    await _add_user(hass, "Asha")
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][WRITERS] == []


async def test_options_lists_non_system_users_only(hass):
    asha = await _add_user(hass, "Asha")
    ravi = await _add_user(hass, "Ravi")
    system = await _add_user(hass, "Supervisor", system=True)
    inactive = await _add_user(hass, "Gone", active=False)

    entry = MockConfigEntry(domain=DOMAIN, options={WRITERS: [ravi.id]})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    values = _option_values(result)
    assert asha.id in values and ravi.id in values
    assert system.id not in values
    assert inactive.id not in values
    assert _default(result) == [ravi.id]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {WRITERS: [asha.id]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[WRITERS] == [asha.id]


async def test_options_rejects_system_user_id(hass):
    system = await _add_user(hass, "Supervisor", system=True)
    entry = MockConfigEntry(domain=DOMAIN, options={WRITERS: []})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {WRITERS: [system.id]}
        )
    assert entry.options[WRITERS] == []


async def test_options_default_drops_deleted_user(hass):
    asha = await _add_user(hass, "Asha")
    gone = await _add_user(hass, "Gone")
    entry = MockConfigEntry(domain=DOMAIN, options={WRITERS: [asha.id, gone.id]})
    entry.add_to_hass(hass)
    await hass.auth.async_remove_user(gone)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert gone.id not in _option_values(result)
    assert _default(result) == [asha.id]


async def test_unload_and_reload(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={WRITERS: []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    first = hass.data[DOMAIN][entry.entry_id]
    assert isinstance(first, KioskStore)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.entry_id not in hass.data.get(DOMAIN, {})
    assert entry.state is config_entries.ConfigEntryState.NOT_LOADED

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    second = hass.data[DOMAIN][entry.entry_id]
    assert isinstance(second, KioskStore)
    assert second is not first


async def test_options_never_offer_the_tv_user(hass):
    tv = await _add_user(hass, "Home Kiosk TV")
    asha = await _add_user(hass, "Asha")
    entry = MockConfigEntry(domain=DOMAIN, data={"tv_user_id": tv.id}, options={WRITERS: []})
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    values = _option_values(result)
    assert asha.id in values
    assert tv.id not in values
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], {WRITERS: [tv.id]})
    assert entry.options[WRITERS] == []
