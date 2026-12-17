"""A notify entity per display sends Home Kiosk messages through Home Assistant's notify action."""

from __future__ import annotations

from datetime import timedelta
import logging

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.const import Platform
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.home_kiosk.const import DOMAIN

from .common import new_id

SECRET_TEXT = "Dinner at Ashavari's"


@pytest.fixture
async def env(hass, hass_admin_user):
    # Writers are ordinary Home Assistant users listed in the writer option.
    writer = await hass.auth.async_create_user("writer-user", group_ids=[GROUP_ID_USER])
    reader = await hass.auth.async_create_user("reader-user", group_ids=[GROUP_ID_USER])
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": [writer.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store = hass.data[DOMAIN][entry.entry_id]
    kiosk_id, tv_id = new_id(), new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await store.async_register(tv_id, "tv", "1.0", user_id="u2")
    await hass.async_block_till_done()
    reg = er.async_get(hass)
    return type(
        "Env",
        (),
        {
            "store": store,
            "admin": hass_admin_user,
            "writer": writer,
            "reader": reader,
            "kiosk_id": kiosk_id,
            "tv_id": tv_id,
            "kiosk": reg.async_get_entity_id(Platform.NOTIFY, DOMAIN, f"home_kiosk_{kiosk_id}_notify"),
            "tv": reg.async_get_entity_id(Platform.NOTIFY, DOMAIN, f"home_kiosk_{tv_id}_notify"),
        },
    )


async def _send(hass, data, user=None):
    ctx = Context(user_id=user.id) if user is not None else Context()
    await hass.services.async_call("notify", "send_message", data, blocking=True, context=ctx)


async def test_each_display_gets_a_notify_entity_named_after_it(hass, env):
    assert env.kiosk == "notify.kiosk"
    assert env.tv == "notify.living_room_tv"
    assert hass.states.get(env.kiosk) is not None


async def test_send_message_becomes_a_one_hour_message_for_that_display(hass, env, freezer, caplog):
    caplog.set_level(logging.DEBUG)
    freezer.move_to("2026-12-18 10:00:00+00:00")
    await _send(hass, {"entity_id": env.kiosk, "message": SECRET_TEXT})
    [ann] = env.store.announcements.overview()
    assert ann["text"] == SECRET_TEXT
    assert ann["targets"] == [env.kiosk_id]
    assert ann["speak"] is False
    assert dt_util.parse_datetime(ann["expires_at"]) == dt_util.utcnow() + timedelta(hours=1)
    assert env.store.announcements.for_device(env.tv_id) == []
    assert SECRET_TEXT not in caplog.text

    # A title goes in front; several targets make one message per display.
    await _send(hass, {"entity_id": [env.kiosk, env.tv], "message": "Leaving now", "title": "Car"})
    texts = {tuple(a["targets"]): a["text"] for a in env.store.announcements.overview()[1:]}
    assert texts == {(env.kiosk_id,): "Car: Leaving now", (env.tv_id,): "Car: Leaving now"}


async def test_send_message_permissions(hass, env):
    await _send(hass, {"entity_id": env.kiosk, "message": "From admin"}, user=env.admin)
    await _send(hass, {"entity_id": env.kiosk, "message": "From writer"}, user=env.writer)
    with pytest.raises(HomeAssistantError, match="Only an administrator"):
        await _send(hass, {"entity_id": env.kiosk, "message": "From reader"}, user=env.reader)
    assert [a["text"] for a in env.store.announcements.overview()] == ["From admin", "From writer"]


async def test_send_message_length_limit_and_message_limit(hass, env):
    # 200 characters, title included.
    # "Note: " is 6 characters, so 194 more is the most that fits.
    await _send(hass, {"entity_id": env.kiosk, "message": "x" * 194, "title": "Note"})
    assert env.store.announcements.overview()[-1]["text"] == "Note: " + "x" * 194
    with pytest.raises(HomeAssistantError, match="not valid"):
        await _send(hass, {"entity_id": env.kiosk, "message": "x" * 195, "title": "Note"})
    with pytest.raises(HomeAssistantError, match="not valid"):
        await _send(hass, {"entity_id": env.kiosk, "message": "   "})
    # A title with no message is not a message.
    for empty in ("", "   "):
        with pytest.raises(HomeAssistantError, match="not valid"):
            await _send(hass, {"entity_id": env.kiosk, "message": empty, "title": "Car"})
    assert all(not a["text"].startswith("Car") for a in env.store.announcements.overview())

    for _ in range(19):
        await _send(hass, {"entity_id": env.kiosk, "message": "Hi"})
    with pytest.raises(HomeAssistantError, match="already 20"):
        await _send(hass, {"entity_id": env.kiosk, "message": "One too many"})


async def test_removed_display_loses_its_notify_entity(hass, env):
    await _send(hass, {"entity_id": env.kiosk, "message": "Hi"})
    await env.store.async_remove_device(env.kiosk_id)
    await hass.async_block_till_done()
    # The display's HA device goes, and its entities with it.
    assert er.async_get(hass).async_get(env.kiosk) is None
    assert hass.states.get(env.kiosk) is None
    # Its messages end too.
    assert env.store.announcements.overview() == []
