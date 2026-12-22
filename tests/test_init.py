"""Tests for setting up the integration (store load and daily purge)."""

from __future__ import annotations

from datetime import timedelta

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from custom_components.home_kiosk.const import (
    CONF_KIOSK_USER_ID,
    CONF_TV_USER_ID,
    DOMAIN,
    KIOSK_USER_NAME,
    STORAGE_KEY,
    STORAGE_VERSION,
    TV_USER_NAME,
)
from custom_components.home_kiosk.pairing import DATA_PAIRING
from custom_components.home_kiosk.store import KioskStore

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

    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    store = hass.data[DOMAIN][entry.entry_id]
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

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert DOMAIN not in hass.data


async def test_removing_the_entry_deletes_the_tv_user_and_its_tokens(hass, hass_admin_user):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager = hass.data[DATA_PAIRING][entry.entry_id]
    started = manager.start(new_id(), "192.168.1.20")
    await manager.approve(started["code"], "Den TV", hass_admin_user)
    token = manager.poll(started["pair_id"])["token"]
    tv_user_id = entry.data[CONF_TV_USER_ID]
    refresh_ids = list((await hass.auth.async_get_user(tv_user_id)).refresh_tokens)
    assert refresh_ids
    assert hass.auth.async_validate_access_token(token) is not None

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert await hass.auth.async_get_user(tv_user_id) is None
    for refresh_id in refresh_ids:
        assert hass.auth.async_get_refresh_token(refresh_id) is None
    assert hass.auth.async_validate_access_token(token) is None
    assert await hass.auth.async_get_user(hass_admin_user.id) is not None


async def test_removing_the_entry_keeps_a_user_it_did_not_create(hass, hass_admin_user):
    renamed = MockUser(name="Den screen").add_to_hass(hass)
    for user_id in (hass_admin_user.id, renamed.id):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_TV_USER_ID: user_id}, options={"writer_user_ids": []}
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.auth.async_get_user(user_id) is not None
    assert renamed.name != TV_USER_NAME


async def test_removing_the_entry_deletes_the_kiosk_user_and_its_tokens(hass, hass_admin_user):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager = hass.data[DATA_PAIRING][entry.entry_id]
    invite = (await manager.create_invite("writer", hass_admin_user))["invite"]
    token = (await manager.redeem(invite, new_id(), "Hall kiosk"))["token"]
    kiosk_user_id = entry.data[CONF_KIOSK_USER_ID]
    refresh = hass.auth.async_validate_access_token(token)
    assert refresh.user.id == kiosk_user_id
    # Confirmed, so only removing the entry can revoke it.
    manager.confirm(next(iter(manager._unconfirmed)), kiosk_user_id, refresh.id)
    assert not manager._unconfirmed

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert await hass.auth.async_get_user(kiosk_user_id) is None
    assert hass.auth.async_get_refresh_token(refresh.id) is None
    assert hass.auth.async_validate_access_token(token) is None
    assert await hass.auth.async_get_user(hass_admin_user.id) is not None


async def test_removing_the_entry_keeps_a_kiosk_user_id_it_did_not_create(hass, hass_admin_user):
    renamed = MockUser(name="Porch screen").add_to_hass(hass)
    for user_id in (hass_admin_user.id, renamed.id):
        entry = MockConfigEntry(
            domain=DOMAIN, data={CONF_KIOSK_USER_ID: user_id}, options={"writer_user_ids": []}
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.auth.async_get_user(user_id) is not None
    assert renamed.name != KIOSK_USER_NAME
