"""Tests for switches, selects, time and sensor entities and per-device HA devices."""

from __future__ import annotations

from datetime import datetime, time, timezone

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import Platform
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.home_kiosk import async_remove_config_entry_device
from custom_components.home_kiosk.const import (
    DEFAULT_DIET,
    DIET_OPTIONS,
    DOMAIN,
    OP_SET_TOGGLE,
    TOGGLE_SCOPE_FESTIVAL,
)
from custom_components.home_kiosk.store import KioskStore

from .common import new_id

UTC = timezone.utc


@pytest.fixture
async def setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    return entry, store


def _catalogue_sample():
    return [
        {
            "id": "diwali",
            "kind": "festival",
            "label_en": "Diwali",
            "label_hi": "दिवाली",
            "default_on": True,
        },
        {
            "id": "republic_day",
            "kind": "holiday",
            "label_en": "Republic Day",
            "label_hi": "गणतंत्र दिवस",
            "default_on": False,
        },
    ]


async def test_switches_created_from_catalogue_with_default_state(hass, setup):
    _entry, store = setup
    await store.async_publish_catalogue(_catalogue_sample())
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    diwali_show = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_festival_diwali")
    rep_show = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_holiday_republic_day")
    diwali_art = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_diwali")
    rep_art = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_republic_day")
    assert all((diwali_show, rep_show, diwali_art, rep_art))

    assert hass.states.get(diwali_show).state == "on"
    assert hass.states.get(rep_show).state == "off"
    assert hass.states.get(diwali_art).state == "on"
    assert hass.states.get(rep_art).state == "on"
    assert hass.states.get("switch.home_kiosk_festival_art").state == "on"


async def test_switch_toggle_writes_store_and_pushes(hass, setup):
    _entry, store = setup
    await store.async_publish_catalogue(_catalogue_sample())
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    rep_show = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_holiday_republic_day")
    diwali_art = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_diwali")

    rev_before = store.revision
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": rep_show}, blocking=True
    )
    assert hass.states.get(rep_show).state == "on"
    assert store.revision == rev_before + 1
    assert store.snapshot()["toggles"]["holiday"]["republic_day"]["on"] is True

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.home_kiosk_festival_art"}, blocking=True
    )
    assert hass.states.get("switch.home_kiosk_festival_art").state == "off"
    assert store.snapshot()["toggles"]["art_all"]["on"] is False

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": diwali_art}, blocking=True
    )
    assert hass.states.get(diwali_art).state == "off"
    assert store.snapshot()["toggles"]["art"]["diwali"]["on"] is False


async def test_catalogue_drop_removes_entities_keeps_toggle(hass, setup):
    _entry, store = setup
    await store.async_publish_catalogue(_catalogue_sample())
    await store.async_apply(
        [{"op": OP_SET_TOGGLE, "scope": TOGGLE_SCOPE_FESTIVAL, "id": "diwali", "on": False}],
        "writer",
    )
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    show_eid = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_festival_diwali")
    art_eid = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_diwali")
    assert show_eid is not None and art_eid is not None

    # Dropping diwali from the catalogue removes its switches from the registry.
    await store.async_publish_catalogue([_catalogue_sample()[1]])
    await hass.async_block_till_done()

    assert reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_festival_diwali") is None
    assert reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_diwali") is None
    assert hass.states.get(show_eid) is None
    assert hass.states.get(art_eid) is None
    # Toggle value stays saved in the store and returns when diwali is republished.
    assert store.snapshot()["toggles"]["festival"]["diwali"]["on"] is False

    await store.async_publish_catalogue(_catalogue_sample())
    await hass.async_block_till_done()
    restored = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_show_festival_diwali")
    assert restored is not None
    assert hass.states.get(restored).state == "off"


async def test_diet_select_options_and_default_not_set(hass, setup):
    _entry, store = setup
    state = hass.states.get("select.home_kiosk_diet")
    assert state is not None
    assert state.state == DEFAULT_DIET == "not_set"
    assert list(state.attributes["options"]) == list(DIET_OPTIONS)

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.home_kiosk_diet", "option": "vegetarian"},
        blocking=True,
    )
    assert hass.states.get("select.home_kiosk_diet").state == "vegetarian"
    assert store.snapshot()["diet"]["value"] == "vegetarian"


async def test_registered_kiosk_gets_device_and_entities(hass, setup, freezer):
    entry, store = setup
    freezer.move_to("2026-12-16T10:00:00+00:00")
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.4.0", user_id="u1")
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    device = dev_reg.async_get_device_by_identifier((DOMAIN, kiosk_id), entry.entry_id)
    assert device is not None
    assert device.name == "Kiosk"
    assert device.model == "Kiosk"
    assert device.sw_version == "1.4.0"

    corner_eid = ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, f"home_kiosk_{kiosk_id}_mic_corner")
    start_eid = ent_reg.async_get_entity_id(Platform.TIME, DOMAIN, f"home_kiosk_{kiosk_id}_night_start")
    end_eid = ent_reg.async_get_entity_id(Platform.TIME, DOMAIN, f"home_kiosk_{kiosk_id}_night_end")
    voice_eid = ent_reg.async_get_entity_id(Platform.SWITCH, DOMAIN, f"home_kiosk_{kiosk_id}_voice_enabled")
    seen_eid = ent_reg.async_get_entity_id(Platform.SENSOR, DOMAIN, f"home_kiosk_{kiosk_id}_last_seen")
    assert all((corner_eid, start_eid, end_eid, voice_eid, seen_eid))

    assert hass.states.get(corner_eid).state == "right"
    assert hass.states.get(start_eid).state == "23:00:00"
    assert hass.states.get(end_eid).state == "06:00:00"
    assert hass.states.get(voice_eid).state == "off"
    assert hass.states.get(seen_eid).state == "2026-12-16T10:00:00+00:00"

    # Mutate each setting through HA services and verify store updates.
    await hass.services.async_call("select", "select_option", {"entity_id": corner_eid, "option": "left"}, blocking=True)
    await hass.services.async_call("time", "set_value", {"entity_id": start_eid, "time": time(22, 15)}, blocking=True)
    await hass.services.async_call("time", "set_value", {"entity_id": end_eid, "time": time(6, 30)}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": voice_eid}, blocking=True)

    saved = store.get_device(kiosk_id).settings
    assert saved["mic_corner"] == "LEFT"
    assert saved["night_start"] == "22:15"
    assert saved["night_end"] == "06:30"
    assert saved["voice_enabled"] is True

    # Heartbeat does not notify listeners, yet the last-seen sensor reads directly from store.devices.
    freezer.move_to("2026-12-16T10:45:00+00:00")
    await store.async_register(kiosk_id, "kiosk", "1.4.0", user_id="u1")
    sensor_entity = hass.data["sensor"].get_entity(seen_eid)
    assert sensor_entity.native_value == datetime(2026, 12, 16, 10, 45, tzinfo=UTC)


async def test_tv_background_select_and_weather_text_entities(hass, setup):
    entry, store = setup
    tv_id = new_id()
    await store.async_register(tv_id, "tv", "0.9.0", user_id="u1")
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    device = dev_reg.async_get_device_by_identifier((DOMAIN, tv_id), entry.entry_id)
    assert device is not None
    assert device.model == "TV"

    device_entities = er.async_entries_for_device(ent_reg, device.id, include_disabled_entities=True)
    assert {e.unique_id for e in device_entities} == {
        f"home_kiosk_{tv_id}_background_style",
        f"home_kiosk_{tv_id}_clock_style",
        f"home_kiosk_{tv_id}_weather_entity",
        f"home_kiosk_{tv_id}_last_seen",
        f"home_kiosk_{tv_id}_notify",
    }
    style_eid = ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, f"home_kiosk_{tv_id}_background_style")
    weather_eid = ent_reg.async_get_entity_id(Platform.TEXT, DOMAIN, f"home_kiosk_{tv_id}_weather_entity")
    assert hass.states.get(style_eid).state == "atmospheric"
    assert hass.states.get(weather_eid).state == "weather.home"
    assert hass.states.get(weather_eid).attributes["max"] == 80
    assert hass.states.get(weather_eid).attributes["mode"] == "text"
    assert hass.states.get(weather_eid).attributes["pattern"] == r"^$|^weather\.[a-z0-9_]{1,64}$"

    events: list[dict] = []
    unsub = store.async_add_listener(lambda: events.append(store.snapshot()))
    await hass.services.async_call("select", "select_option", {"entity_id": style_eid, "option": "aurora"}, blocking=True)
    await hass.services.async_call("text", "set_value", {"entity_id": weather_eid, "value": "weather.garden"}, blocking=True)
    unsub()

    assert dict(store.get_device(tv_id).settings) == {
        "background_style": "AURORA",
        "weather_entity": "weather.garden",
        "clock_style": "GLASS",
        "animations": False,
    }
    # Each change pushed to subscribers (listeners) with the new settings.
    assert len(events) == 2
    pushed = next(d for d in events[-1]["devices"] if d["device_id"] == tv_id)
    assert pushed["settings"]["background_style"] == "AURORA"
    assert pushed["settings"]["weather_entity"] == "weather.garden"

    # An invalid value is refused and leaves the setting alone.
    with pytest.raises(Exception):
        await hass.services.async_call("text", "set_value", {"entity_id": weather_eid, "value": "light.x"}, blocking=True)
    assert store.get_device(tv_id).settings["weather_entity"] == "weather.garden"


@pytest.mark.parametrize("kind", ["kiosk", "tv"])
async def test_clock_style_select_entity(hass, setup, kind):
    _entry, store = setup
    device_id = new_id()
    await store.async_register(device_id, kind, "1.0", user_id="u1")
    await hass.async_block_till_done()

    ent_reg = er.async_get(hass)
    clock_eid = ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, f"home_kiosk_{device_id}_clock_style")
    assert clock_eid is not None
    state = hass.states.get(clock_eid)
    assert state.state == "glass"
    assert list(state.attributes["options"]) == ["glass", "luminous"]

    events: list[dict] = []
    unsub = store.async_add_listener(lambda: events.append(store.snapshot()))
    await hass.services.async_call("select", "select_option", {"entity_id": clock_eid, "option": "luminous"}, blocking=True)
    unsub()
    await hass.async_block_till_done()

    assert store.get_device(device_id).settings["clock_style"] == "LUMINOUS"
    assert hass.states.get(clock_eid).state == "luminous"
    pushed = next(d for d in events[-1]["devices"] if d["device_id"] == device_id)
    assert pushed["settings"]["clock_style"] == "LUMINOUS"

    with pytest.raises(Exception):
        await hass.services.async_call("select", "select_option", {"entity_id": clock_eid, "option": "neon"}, blocking=True)
    assert store.get_device(device_id).settings["clock_style"] == "LUMINOUS"


async def test_remove_config_entry_device_removes_store_device(hass, setup):
    entry, store = setup
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    hub_dev = dev_reg.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    kiosk_dev = dev_reg.async_get_device_by_identifier((DOMAIN, kiosk_id), entry.entry_id)
    assert hub_dev is not None and kiosk_dev is not None

    # Hub device cannot be deleted directly while entry is loaded.
    assert await async_remove_config_entry_device(hass, entry, hub_dev) is False
    # Registered kiosk device is allowed and removes it from store.
    assert await async_remove_config_entry_device(hass, entry, kiosk_dev) is True
    assert store.get_device(kiosk_id) is None


async def test_stale_photo_interval_entity_removed_on_setup(hass):
    kiosk_id = new_id()
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    stale_uid = f"home_kiosk_{kiosk_id}_photo_interval"
    ent_reg.async_get_or_create("select", DOMAIN, stale_uid, config_entry=entry)
    assert ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, stale_uid) is not None

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await hass.async_block_till_done()

    assert ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, stale_uid) is None
    assert (
        ent_reg.async_get_entity_id(Platform.SELECT, DOMAIN, f"home_kiosk_{kiosk_id}_mic_corner")
        is not None
    )


async def test_rename_updates_device_registry_name(hass, setup):
    entry, store = setup
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await hass.async_block_till_done()

    dev_reg = dr.async_get(hass)
    assert dev_reg.async_get_device_by_identifier((DOMAIN, kiosk_id), entry.entry_id).name == "Kiosk"

    await store.async_rename_device(kiosk_id, "Pantry Kiosk")
    await hass.async_block_till_done()
    assert dev_reg.async_get_device_by_identifier((DOMAIN, kiosk_id), entry.entry_id).name == "Pantry Kiosk"


async def test_weather_text_pattern_allows_empty_and_refuses_others(hass, setup):
    entry, store = setup
    tv_id = new_id()
    await store.async_register(tv_id, "tv", "0.9.0", user_id="u1")
    await hass.async_block_till_done()
    weather_eid = er.async_get(hass).async_get_entity_id(
        Platform.TEXT, DOMAIN, f"home_kiosk_{tv_id}_weather_entity"
    )

    # Empty turns the weather line off and must stay allowed.
    await hass.services.async_call("text", "set_value", {"entity_id": weather_eid, "value": ""}, blocking=True)
    assert store.get_device(tv_id).settings["weather_entity"] == ""
    assert hass.states.get(weather_eid).state == ""

    # The pattern refuses before the store sees it.
    for bad in ("weather.", "Weather.home", "sensor.home"):
        with pytest.raises(ValueError):
            await hass.services.async_call("text", "set_value", {"entity_id": weather_eid, "value": bad}, blocking=True)
    # Python's `$` also matches before a final newline; the store's full match refuses it.
    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            "text", "set_value", {"entity_id": weather_eid, "value": "weather.home\n"}, blocking=True
        )
    assert store.get_device(tv_id).settings["weather_entity"] == ""


async def test_remove_config_entry_device_logs_store_refusal(hass, setup, caplog):
    entry, store = setup
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    await hass.async_block_till_done()
    kiosk_dev = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, kiosk_id), entry.entry_id)
    # Gone from the store already (e.g. removed in the panel): the store refuses.
    await store.async_remove_device(kiosk_id)

    caplog.set_level("DEBUG", logger="custom_components.home_kiosk")
    assert await async_remove_config_entry_device(hass, entry, kiosk_dev) is True
    refused = [r for r in caplog.records if "store refused" in r.getMessage()]
    assert len(refused) == 1
    assert "unknown_device" in refused[0].getMessage()
    assert kiosk_id not in refused[0].getMessage()


async def test_art_switch_unavailable_for_items_with_no_art(hass, setup):
    _entry, store = setup
    items = _catalogue_sample()
    items[1] = {**items[1], "art": "none"}
    items[0] = {**items[0], "art": "scene"}
    await store.async_publish_catalogue(items)
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    diwali_art = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_diwali")
    rep_art = reg.async_get_entity_id(Platform.SWITCH, DOMAIN, "home_kiosk_art_republic_day")
    assert hass.states.get(diwali_art).state == "on"
    assert hass.states.get(rep_art).state == "unavailable"
