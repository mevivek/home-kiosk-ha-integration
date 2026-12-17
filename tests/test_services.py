"""Tests for the family-date services and the Calendar UI decision. All names are invented."""

from __future__ import annotations

import logging

import pytest
from pytest_homeassistant_custom_component.common import CLIENT_ID, MockConfigEntry, MockUser

from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError

from custom_components.home_kiosk.const import DOMAIN

from .common import date_item, new_id

SECRET_NAME = "Ashavari"
ENTITY_ID = "calendar.home_kiosk_family_dates"


@pytest.fixture
async def env(hass, hass_admin_user):
    writer = MockUser(name="writer-user").add_to_hass(hass)
    # A normal Home Assistant user: full control of entities, not an admin.
    reader = await hass.auth.async_create_user("reader-user", group_ids=[GROUP_ID_USER])
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": [writer.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store = hass.data[DOMAIN][entry.entry_id]
    return type("Env", (), {"store": store, "entry": entry, "admin": hass_admin_user, "writer": writer, "reader": reader})


def _live(store):
    return [d for d in store.family_dates if not d.deleted]


async def _call(hass, service, data, user=None, **kw):
    ctx = Context(user_id=user.id) if user is not None else Context()
    return await hass.services.async_call(DOMAIN, service, data, blocking=True, context=ctx, **kw)


async def test_services_add_update_delete(hass, env):
    add = {"name": "Asha", "kind": "birthday", "month": 4, "day": 12, "year": 1990}
    result = await _call(hass, "add_family_date", add, env.writer, return_response=True)
    did = result["id"]
    (d,) = _live(env.store)
    assert (d.id, d.name, d.kind, d.month, d.day, d.year) == (did, "Asha", "birthday", 4, 12, 1990)

    # Admin may update; omitted fields are kept, year null clears it.
    await _call(hass, "update_family_date", {"id": did, "name": "Asha K", "year": None}, env.admin)
    (d,) = _live(env.store)
    assert (d.name, d.kind, d.month, d.day, d.year) == ("Asha K", "birthday", 4, 12, None)

    await _call(hass, "delete_family_date", {"id": did}, env.admin)
    assert not _live(env.store)
    assert [x.deleted for x in env.store.family_dates] == [True]

    # An automation (no user) may call.
    await _call(hass, "add_family_date", {"name": "Ravi", "kind": "other", "month": 2, "day": 29})
    assert [x.name for x in _live(env.store)] == ["Ravi"]


async def test_service_refused_for_non_writer(hass, env, caplog):
    did = new_id()
    await env.store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name=SECRET_NAME)}], "u")
    before = env.store.revision
    caplog.set_level(logging.DEBUG)
    calls = [
        ("add_family_date", {"name": SECRET_NAME, "kind": "other", "month": 1, "day": 1}),
        ("update_family_date", {"id": did, "name": "Other"}),
        ("delete_family_date", {"id": did}),
    ]
    for service, data in calls:
        with pytest.raises(HomeAssistantError) as err:
            await _call(hass, service, data, env.reader)
        assert SECRET_NAME not in str(err.value)
    # A context naming a user that does not exist is refused too.
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "delete_family_date", {"id": did}, blocking=True, context=Context(user_id="missing")
        )
    assert env.store.revision == before
    assert [d.name for d in _live(env.store)] == [SECRET_NAME]
    assert SECRET_NAME not in caplog.text


async def test_service_bad_input_leaks_nothing(hass, env):
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "add_family_date", {"name": SECRET_NAME, "kind": "other", "month": 2, "day": 31}, env.admin)
    assert SECRET_NAME not in str(err.value)
    with pytest.raises(HomeAssistantError):
        await _call(hass, "update_family_date", {"id": new_id(), "name": "x"}, env.admin)
    with pytest.raises(HomeAssistantError):
        await _call(hass, "delete_family_date", {"id": new_id()}, env.admin)
    assert not _live(env.store)


async def test_calendar_ui_open_to_any_user_services_are_not(hass, env, hass_ws_client):
    """The owner's decision: HA's Calendar screen has no user check; the services do."""
    refresh = await hass.auth.async_create_refresh_token(env.reader, CLIENT_ID)
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await client.send_json_auto_id(
        {
            "type": "calendar/event/create",
            "entity_id": ENTITY_ID,
            "event": {"dtstart": "2027-04-12", "dtend": "2027-04-13", "summary": "Asha"},
        }
    )
    resp = await client.receive_json(timeout=10)
    assert resp["success"] is True, resp
    assert [d.name for d in _live(env.store)] == ["Asha"]

    with pytest.raises(HomeAssistantError):
        await _call(hass, "add_family_date", {"name": "Ravi", "kind": "other", "month": 1, "day": 1}, env.reader)
    assert [d.name for d in _live(env.store)] == ["Asha"]


async def test_clear_year_flag(hass, env):
    did = new_id()
    await env.store.async_apply([{"op": "upsert_date", "date": date_item(id=did, year=1990)}], "u")
    await _call(hass, "update_family_date", {"id": did, "name": "Asha K"}, env.admin)
    assert _live(env.store)[0].year == 1990
    await _call(hass, "update_family_date", {"id": did, "clear_year": False}, env.admin)
    assert _live(env.store)[0].year == 1990
    await _call(hass, "update_family_date", {"id": did, "clear_year": True}, env.admin)
    assert _live(env.store)[0].year is None
    # Asking to clear and set the year together is refused, nothing changes.
    with pytest.raises(HomeAssistantError):
        await _call(hass, "update_family_date", {"id": did, "clear_year": True, "year": 1991}, env.admin)
    assert _live(env.store)[0].year is None


@pytest.mark.parametrize("who", ["writer", "automation"])
async def test_writer_and_automation_may_update_and_delete(hass, env, who):
    user = env.writer if who == "writer" else None
    did = new_id()
    await env.store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name="Asha")}], "u")
    await _call(hass, "update_family_date", {"id": did, "name": "Asha K"}, user)
    assert [d.name for d in _live(env.store)] == ["Asha K"]
    await _call(hass, "delete_family_date", {"id": did}, user)
    assert not _live(env.store)


async def test_non_writer_may_update_and_delete_through_calendar_ui(hass, env, hass_ws_client):
    refresh = await hass.auth.async_create_refresh_token(env.reader, CLIENT_ID)
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    did = new_id()
    await env.store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name="Asha", month=4, day=12)}], "u")
    await client.send_json_auto_id(
        {
            "type": "calendar/event/update",
            "entity_id": ENTITY_ID,
            "uid": did,
            "event": {"dtstart": "2027-04-12", "dtend": "2027-04-13", "summary": "Asha K"},
        }
    )
    resp = await client.receive_json(timeout=10)
    assert resp["success"] is True, resp
    assert [d.name for d in _live(env.store)] == ["Asha K"]
    await client.send_json_auto_id({"type": "calendar/event/delete", "entity_id": ENTITY_ID, "uid": did})
    resp = await client.receive_json(timeout=10)
    assert resp["success"] is True, resp
    assert not _live(env.store)


async def test_announce_action(hass, env):
    from homeassistant.helpers import device_registry as dr

    kiosk_id, tv_id = new_id(), new_id()
    await env.store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await env.store.async_register(tv_id, "tv", "1.0", user_id="u2")
    await hass.async_block_till_done()
    dev_reg = dr.async_get(hass)
    ha_kiosk = dev_reg.async_get_device_by_identifier((DOMAIN, kiosk_id), env.entry.entry_id)
    ha_hub = dev_reg.async_get_device_by_identifier((DOMAIN, env.entry.entry_id), env.entry.entry_id)

    # An automation (no user), to one display, spoken, for 1 hour 30 minutes.
    result = await _call(
        hass,
        "announce",
        {"text": "Bins go out tonight", "targets": [ha_kiosk.id], "speak": True, "duration": {"hours": 1, "minutes": 30}},
        return_response=True,
    )
    [ann] = env.store.announcements.overview()
    assert result == {"id": ann["id"]}
    assert ann["targets"] == [kiosk_id] and ann["speak"] is True and ann["expires_at"] is not None
    assert env.store.announcements.for_device(tv_id) == []

    # A writer, to all displays (no targets), until cancelled.
    await _call(hass, "announce", {"text": "Hello"}, user=env.writer)
    latest = env.store.announcements.overview()[-1]
    assert latest["targets"] == "all" and latest["expires_at"] is None and latest["speak"] is False

    # A plain user may not; bad text, the hub device and a bad duration are refused.
    with pytest.raises(HomeAssistantError, match="Only an administrator"):
        await _call(hass, "announce", {"text": "Hi"}, user=env.reader)
    with pytest.raises(HomeAssistantError, match="not valid"):
        await _call(hass, "announce", {"text": "x" * 201})
    with pytest.raises(HomeAssistantError, match="not a Home Kiosk display"):
        await _call(hass, "announce", {"text": "Hi", "targets": [ha_hub.id]})
    with pytest.raises(HomeAssistantError, match="not a Home Kiosk display"):
        await _call(hass, "announce", {"text": "Hi", "targets": ["missing-device"]})
    with pytest.raises(HomeAssistantError, match="not valid"):
        await _call(hass, "announce", {"text": "Hi", "duration": {"days": 31}})
    with pytest.raises(HomeAssistantError, match="not valid"):
        await _call(hass, "announce", {"text": "Hi", "duration": {"weeks": 1}})
    assert len(env.store.announcements.overview()) == 2

    # Durations: NaN, infinity, negative and under a second are refused with
    # the fixed message; empty or zero means until cancelled.
    for bad in (float("nan"), float("inf"), -5, 0.5, {"milliseconds": 500}, {"hours": float("nan")}, {"days": 1e308, "hours": 1e308}, {"minutes": -1}, True):
        with pytest.raises(HomeAssistantError, match="not valid"):
            await _call(hass, "announce", {"text": "Hi", "duration": bad})
    for forever in ({}, 0, {"hours": 0, "minutes": 0}):
        await _call(hass, "announce", {"text": "Forever", "duration": forever})
        assert env.store.announcements.overview()[-1]["expires_at"] is None
