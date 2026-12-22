"""Tests for the home_kiosk/* WebSocket API (the security boundary).

All names are invented. Users: the default client is an admin; `writer` is a
non-admin user named in the writer option; `reader` and `other` are
non-admin users who are not writers.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import (
    CLIENT_ID,
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from homeassistant.helpers import device_registry as dr

from custom_components.home_kiosk import const
from custom_components.home_kiosk.const import DOMAIN

from .common import date_item, new_id

API = const.API_VERSION
SECRET_NAME = "Ashavari"
# A missing reply fails the test instead of hanging it.
RECV_TIMEOUT = 10


def _catalogue_item(cid: str = "holi") -> dict:
    return {"id": cid, "kind": "festival", "label_en": "Holi", "label_hi": "होली", "default_on": True}


async def _token(hass, user: MockUser) -> str:
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return hass.auth.async_create_access_token(refresh)


@pytest.fixture
async def env(hass, hass_ws_client, hass_admin_user):
    """A loaded entry, its store, and connected clients for each kind of user."""
    writer = MockUser(name="writer-user").add_to_hass(hass)
    reader = MockUser(name="reader-user").add_to_hass(hass)
    other = MockUser(name="other-user").add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, options={const.CONF_WRITER_USER_IDS: [writer.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store = hass.data[DOMAIN][entry.entry_id]

    async def client_for(user):
        return await hass_ws_client(hass, await _token(hass, user))

    return SimpleNamespace(
        entry=entry,
        store=store,
        admin_user=hass_admin_user,
        writer_user=writer,
        reader_user=reader,
        other_user=other,
        admin=await hass_ws_client(hass),
        writer=await client_for(writer),
        reader=await client_for(reader),
        other=await client_for(other),
        client_for=client_for,
    )


async def _call(client, payload: dict) -> dict:
    await client.send_json_auto_id(dict(payload))
    return await client.receive_json(timeout=RECV_TIMEOUT)


def _err(resp: dict) -> str:
    assert resp["success"] is False, resp
    return resp["error"]["code"]


def _ok(resp: dict):
    assert resp["success"] is True, resp
    return resp["result"]


async def _register(client, device_id=None, kind="kiosk", app_version="1.0.0") -> dict:
    return await _call(
        client,
        {
            "type": "home_kiosk/register",
            "api_version": API,
            "device_id": device_id or new_id(),
            "kind": kind,
            "app_version": app_version,
        },
    )


# --------------------------------------------------------------------------- register/snapshot


async def test_register_and_snapshot_roundtrip(hass, env):
    device_id = new_id()
    result = _ok(await _register(env.writer, device_id))
    assert result == {
        "api_version": API,
        "device_id": device_id,
        "name": "Kiosk",
        "settings": dict(const.KIOSK_DEFAULTS),
        "features": ["device_details", "art_kinds", "announcements", "animations"],
    }

    live, gone = new_id(), new_id()
    await env.store.async_apply(
        [
            {"op": "upsert_date", "date": date_item(id=live)},
            {"op": "upsert_date", "date": date_item(id=gone, name="Ravi")},
        ],
        env.writer_user.id,
    )
    await env.store.async_apply([{"op": "delete_date", "id": gone}], env.writer_user.id)

    # Any signed-in user may read.
    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert set(snap) == {
        "api_version",
        "epoch",
        "revision",
        "family_dates",
        "catalogue",
        "toggles",
        "diet",
        "devices",
    }
    assert snap["api_version"] == API
    assert snap["revision"] == env.store.revision
    assert snap["epoch"] == env.store.epoch
    # Tombstones are included.
    assert {(d["id"], d["deleted"]) for d in snap["family_dates"]} == {(live, False), (gone, True)}
    [device] = snap["devices"]
    assert device["device_id"] == device_id
    # The binding is shown to admins only.
    assert "owner_user_id" not in device
    admin_snap = _ok(await _call(env.admin, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert admin_snap["devices"][0]["owner_user_id"] == env.writer_user.id
    # Rejection counts are not in the snapshot (admin-only sync_status has them).
    assert "rejections" not in snap


async def test_api_version_mismatch(hass, env):
    device_id = new_id()
    commands = [
        {"type": "home_kiosk/register", "device_id": device_id, "kind": "kiosk", "app_version": None},
        {"type": "home_kiosk/snapshot"},
        {"type": "home_kiosk/subscribe", "after_revision": 0},
        {"type": "home_kiosk/apply", "edits": []},
        {"type": "home_kiosk/publish_catalogue", "items": []},
        {"type": "home_kiosk/device_settings", "device_id": device_id, "settings": {}},
    ]
    for client in (env.admin, env.writer):
        for command in commands:
            assert _err(await _call(client, {**command, "api_version": 2})) == "api_version_mismatch"
            assert _err(await _call(client, {**command, "api_version": 0})) == "api_version_mismatch"
            # Not an int: a format error, never a 500.
            assert _err(await _call(client, {**command, "api_version": "1"})) == "invalid_format"
            assert _err(await _call(client, {**command, "api_version": True})) == "invalid_format"
            assert _err(await _call(client, dict(command))) == "invalid_format"
    # Nothing was registered or changed.
    assert env.store.revision == 0
    assert env.store.devices == ()
    # Admin commands may carry api_version too, and it is checked.
    resp = await _call(
        env.admin,
        {"type": "home_kiosk/rename_device", "api_version": 2, "device_id": device_id, "name": "Hall"},
    )
    assert _err(resp) == "api_version_mismatch"


# --------------------------------------------------------------------------- writers


async def test_apply_refused_for_non_writer(hass, env):
    edits = [{"op": "upsert_date", "date": date_item()}]
    before = env.store.snapshot()

    for client in (env.reader, env.other):
        resp = await _call(client, {"type": "home_kiosk/apply", "api_version": API, "edits": edits})
        assert _err(resp) == "unauthorized"
        resp = await _call(
            client,
            {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": [_catalogue_item()]},
        )
        assert _err(resp) == "unauthorized"

    assert env.store.revision == 0
    assert env.store.snapshot() == before
    # A refused caller is not counted as refused edits: nothing was even read.
    assert dict(env.store.rejection_counts) == {}

    # The writer may.
    result = _ok(await _call(env.writer, {"type": "home_kiosk/apply", "api_version": API, "edits": edits}))
    assert result == {"revision": 1, "rejected": []}

    # Options are read live: dropping the writer takes effect on the next call.
    hass.config_entries.async_update_entry(env.entry, options={const.CONF_WRITER_USER_IDS: []})
    resp = await _call(
        env.writer,
        {"type": "home_kiosk/apply", "api_version": API, "edits": [{"op": "set_diet", "value": "jain"}]},
    )
    assert _err(resp) == "unauthorized"
    assert env.store.revision == 1
    assert env.store.snapshot()["diet"]["value"] == "not_set"


async def test_admin_may_write(hass, env):
    hass.config_entries.async_update_entry(env.entry, options={const.CONF_WRITER_USER_IDS: []})
    result = _ok(
        await _call(
            env.admin,
            {
                "type": "home_kiosk/apply",
                "api_version": API,
                "edits": [
                    {"op": "upsert_date", "date": date_item()},
                    {"op": "set_diet", "value": "pizza"},
                ],
            },
        )
    )
    assert result == {"revision": 1, "rejected": [{"index": 1, "reason": "invalid_diet"}]}
    result = _ok(
        await _call(
            env.admin,
            {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": [_catalogue_item()]},
        )
    )
    assert result == {"revision": 2}
    assert env.store.snapshot()["catalogue"] == [_catalogue_item()]

    # A bad catalogue item refuses the whole publish, without echoing it.
    bad = {**_catalogue_item("diwali"), "label_en": SECRET_NAME * 11}
    resp = await _call(
        env.admin, {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": [bad]}
    )
    assert _err(resp) == "invalid_format"
    assert SECRET_NAME not in resp["error"]["message"]
    assert env.store.revision == 2


# --------------------------------------------------------------------------- devices


async def test_device_settings_ignores_legacy_photo_interval(hass, env):
    device_id = new_id()
    _ok(await _register(env.writer, device_id))

    def settings_call(settings):
        return {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": device_id,
            "settings": settings,
        }

    # An older kiosk build may still send photo_interval: accepted, not stored.
    _ok(await _call(env.writer, settings_call({"photo_interval": "H1", "mic_corner": "LEFT"})))
    stored = dict(env.store.get_device(device_id).settings)
    assert stored["mic_corner"] == "LEFT"
    assert "photo_interval" not in stored
    _ok(await _call(env.writer, settings_call({"photo_interval": "H1"})))
    assert "photo_interval" not in env.store.get_device(device_id).settings


async def test_rename_device_updates_device_registry_name(hass, env):
    device_id = new_id()
    _ok(await _register(env.writer, device_id))
    await hass.async_block_till_done()
    dev_reg = dr.async_get(hass)
    ha_device = dev_reg.async_get_device_by_identifier((DOMAIN, device_id), env.entry.entry_id)
    assert ha_device is not None
    assert ha_device.name == "Kiosk"

    _ok(await _call(env.admin, {"type": "home_kiosk/rename_device", "device_id": device_id, "name": "Pantry"}))
    await hass.async_block_till_done()
    assert env.store.get_device(device_id).name == "Pantry"
    assert dev_reg.async_get_device_by_identifier((DOMAIN, device_id), env.entry.entry_id).name == "Pantry"


async def test_device_settings_only_own_and_valid(hass, env):
    device_id = new_id()
    _ok(await _register(env.writer, device_id))
    revision = env.store.revision

    def settings_call(settings, target=device_id):
        return {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": target,
            "settings": settings,
        }

    # Another user's device, also for a writer who is not its owner.
    assert _err(await _call(env.other, settings_call({"mic_corner": "LEFT"}))) == "unauthorized"
    reader_device = new_id()
    _ok(await _register(env.reader, reader_device))
    revision = env.store.revision
    resp = await _call(env.writer, settings_call({"mic_corner": "LEFT"}, reader_device))
    assert _err(resp) == "unauthorized"
    # An unknown key, a bad value, a wrong type, a non-dict.
    assert _err(await _call(env.writer, settings_call({"brightness": 3}))) == "invalid_format"
    assert _err(await _call(env.writer, settings_call({"clock_style": "NEON"}))) == "invalid_format"
    assert _err(await _call(env.writer, settings_call({"voice_enabled": "yes"}))) == "invalid_format"
    assert _err(await _call(env.writer, settings_call({"night_start": "24:00"}))) == "invalid_format"
    assert _err(await _call(env.writer, settings_call(["mic_corner"]))) == "invalid_format"
    # A partly good change is refused whole.
    resp = await _call(env.writer, settings_call({"mic_corner": "LEFT", "night_end": "6am"}))
    assert _err(resp) == "invalid_format"
    # An unknown device.
    assert _err(await _call(env.writer, settings_call({"mic_corner": "LEFT"}, new_id()))) == "not_found"
    # Not a uuid4.
    assert _err(await _call(env.writer, settings_call({"mic_corner": "LEFT"}, "kitchen"))) == "invalid_format"

    assert env.store.revision == revision
    assert all(dict(d.settings) == dict(const.KIOSK_DEFAULTS) for d in env.store.devices)

    # Its own user may.
    result = _ok(await _call(env.writer, settings_call({"mic_corner": "LEFT"})))
    assert result == {"revision": revision + 1}
    # And an admin may set any device's settings.
    result = _ok(await _call(env.admin, settings_call({"voice_enabled": True})))
    assert result == {"revision": revision + 2}
    device = env.store.get_device(device_id)
    assert device.settings["mic_corner"] == "LEFT"
    assert device.settings["voice_enabled"] is True
    assert dict(env.store.get_device(reader_device).settings) == dict(const.KIOSK_DEFAULTS)


async def test_presence_sensor_ws_round_trip_and_subscribe(hass, env):
    device_id = new_id()
    result = _ok(await _register(env.reader, device_id))
    assert result["settings"]["presence_sensor"] == ""
    revision = env.store.revision

    def call(settings, target=device_id):
        return {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": target,
            "settings": settings,
        }

    def snapshot_settings(snapshot):
        return next(d for d in snapshot["devices"] if d["device_id"] == device_id)["settings"]

    sub = {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": revision, "epoch": env.store.epoch}
    await env.reader.send_json_auto_id(sub)
    resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    sub_id = resp["id"]
    assert resp["success"] is True
    replay = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert replay["event"]["changes"] == []

    sensor = "binary_sensor.hall_motion"
    # An admin makes the change on another connection, so the event is the next message here.
    assert _ok(await _call(env.admin, call({"presence_sensor": sensor}))) == {"revision": revision + 1}
    msg = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert msg["id"] == sub_id
    changed = next(c for c in msg["event"]["changes"] if c["type"] == "device")
    assert changed["device"]["settings"]["presence_sensor"] == sensor

    snap = _ok(await _call(env.admin, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert snapshot_settings(snap)["presence_sensor"] == sensor
    assert env.store.get_device(device_id).settings["presence_sensor"] == sensor

    for bad in ("sensor.x", "binary_sensor.Hall", "binary_sensor.", "binary_sensor.h\u0661ll", 1, None):
        assert _err(await _call(env.admin, call({"presence_sensor": bad}))) == "invalid_format"
    assert env.store.get_device(device_id).settings["presence_sensor"] == sensor
    assert env.store.revision == revision + 1

    # Clearing it stores "".
    assert _ok(await _call(env.admin, call({"presence_sensor": ""}))) == {"revision": revision + 2}
    assert env.store.get_device(device_id).settings["presence_sensor"] == ""


async def test_tv_refuses_presence_sensor_ws(hass, env):
    tv_id = new_id()
    result = _ok(await _register(env.reader, tv_id, kind="tv"))
    assert "presence_sensor" not in result["settings"]
    revision = env.store.revision
    msg = {
        "type": "home_kiosk/device_settings",
        "api_version": API,
        "device_id": tv_id,
        "settings": {"presence_sensor": "binary_sensor.hall_motion"},
    }
    # The TV's own user cannot write other keys at all; an admin is refused the key by the schema.
    assert _err(await _call(env.reader, msg)) == "unauthorized"
    assert _err(await _call(env.admin, msg)) == "invalid_format"
    assert env.store.revision == revision
    assert "presence_sensor" not in env.store.get_device(tv_id).settings


async def test_tv_device_settings_ws_accepts_new_keys(hass, env):
    tv_id = new_id()
    # The TV registers as its own (non-writer) user; an admin changes its settings (the TV
    # user itself may only set `animations`, see the tests below).
    _ok(await _register(env.reader, tv_id, kind="tv"))
    revision = env.store.revision

    def call(settings):
        return {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": tv_id,
            "settings": settings,
        }

    result = _ok(
        await _call(
            env.admin,
            call({"background_style": "MINIMAL", "weather_entity": "weather.garden"}),
        )
    )
    assert result == {"revision": revision + 1}
    assert dict(env.store.get_device(tv_id).settings) == {
        "background_style": "MINIMAL",
        "weather_entity": "weather.garden",
        "clock_style": "GLASS",
    }
    assert _err(await _call(env.admin, call({"photo_interval": "H1"}))) == "invalid_format"
    assert _err(await _call(env.admin, call({"weather_entity": "light.x"}))) == "invalid_format"
    assert _err(await _call(env.admin, call({"background_style": "NIGHT"}))) == "invalid_format"
    assert env.store.revision == revision + 1


@pytest.mark.parametrize("kind", ["kiosk", "tv"])
async def test_clock_style_ws_round_trip(hass, env, kind):
    device_id = new_id()
    _ok(await _register(env.reader, device_id, kind=kind))
    revision = env.store.revision
    # A TV's own user may only set animations; its clock style is changed from the panel (admin).
    actor = env.reader if kind == "kiosk" else env.admin

    def call(settings):
        return {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": device_id,
            "settings": settings,
        }

    def snapshot_settings(snapshot):
        return next(d for d in snapshot["devices"] if d["device_id"] == device_id)["settings"]

    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert snapshot_settings(snap)["clock_style"] == "GLASS"

    assert _ok(await _call(actor, call({"clock_style": "LUMINOUS"}))) == {"revision": revision + 1}
    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert snapshot_settings(snap)["clock_style"] == "LUMINOUS"

    for bad in ("luminous", "NEON", 1):
        assert _err(await _call(actor, call({"clock_style": bad}))) == "invalid_format"
    assert env.store.get_device(device_id).settings["clock_style"] == "LUMINOUS"
    assert env.store.revision == revision + 1


async def test_device_id_bound_to_first_user(hass, env, hass_storage, freezer):
    device_id = new_id()
    _ok(await _register(env.reader, device_id))
    revision = env.store.revision

    # Another user, writer or admin, cannot take the id over.
    for client in (env.other, env.writer, env.admin):
        assert _err(await _register(client, device_id)) == "unauthorized"
    assert env.store.revision == revision
    [device] = env.store.devices
    assert device.owner_user_id == env.reader_user.id

    # The first user registers again freely (a heartbeat).
    result = _ok(await _register(env.reader, device_id))
    assert result["device_id"] == device_id
    assert env.store.revision == revision

    # The binding is saved.
    freezer.tick(const.SAVE_DELAY_SECONDS + 1)
    await env.store.async_shutdown()
    [saved] = hass_storage[const.STORAGE_KEY]["data"]["devices"]
    assert saved["owner_user_id"] == env.reader_user.id

    # A different kind on the same id is a format error.
    assert _err(await _register(env.reader, device_id, kind="tv")) == "invalid_format"


async def test_register_limits_and_formats(hass, env):
    assert _err(await _register(env.writer, "not-a-uuid")) == "invalid_format"
    assert _err(await _register(env.writer, kind="toaster")) == "invalid_format"
    assert _err(await _register(env.writer, app_version=7)) == "invalid_format"
    assert _err(await _register(env.writer, app_version="x" * 41)) == "invalid_format"
    for _ in range(const.MAX_DEVICES):
        _ok(await _register(env.writer))
    assert _err(await _register(env.writer)) == "limit_exceeded"
    assert len(env.store.devices) == const.MAX_DEVICES


async def test_non_writer_may_register_three_devices(hass, env):
    for _ in range(const.MAX_DEVICES_PER_NON_WRITER):
        _ok(await _register(env.reader))
    revision = env.store.revision
    assert _err(await _register(env.reader)) == "limit_exceeded"
    assert _err(await _register(env.reader, kind="tv")) == "limit_exceeded"
    assert env.store.revision == revision
    # Its own devices still heartbeat.
    own = env.store.devices[0].device_id
    _ok(await _register(env.reader, own))
    # Other users have their own allowance; writers and admins only the global cap.
    _ok(await _register(env.other))
    for _ in range(const.MAX_DEVICES_PER_NON_WRITER + 1):
        _ok(await _register(env.writer))
    _ok(await _register(env.admin))
    assert len(env.store.devices) == 2 * const.MAX_DEVICES_PER_NON_WRITER + 3


async def test_legacy_unbound_device_settings_admin_only(hass, env):
    # A device saved before bindings existed has no owner.
    device_id = new_id()
    await env.store.async_register(device_id, "kiosk", "1.0")
    assert env.store.get_device(device_id).owner_user_id is None
    revision = env.store.revision
    call = {
        "type": "home_kiosk/device_settings",
        "api_version": API,
        "device_id": device_id,
        "settings": {"mic_corner": "LEFT"},
    }
    for client in (env.writer, env.reader):
        assert _err(await _call(client, call)) == "unauthorized"
    assert env.store.revision == revision
    assert _ok(await _call(env.admin, call)) == {"revision": revision + 1}


# --------------------------------------------------------------------------- subscribe


async def test_subscribe_replays_after_revision_and_unsubscribes(hass, env):
    store = env.store
    live, gone = new_id(), new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=live)}], env.writer_user.id)
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=gone)}], env.writer_user.id)
    await store.async_apply([{"op": "delete_date", "id": gone}], env.writer_user.id)
    epoch = store.epoch
    baseline = len(store._listeners)

    sub = {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": 1, "epoch": epoch}
    await env.reader.send_json_auto_id(sub)
    resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    sub_id = resp["id"]
    assert resp["success"] is True
    replay = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert replay["id"] == sub_id
    assert replay["type"] == "event"
    event = replay["event"]
    assert event["revision"] == 3
    assert [(c["revision"], c["item"]["id"], c["item"]["deleted"]) for c in event["changes"]] == [
        (2, gone, False),
        (3, gone, True),
    ]
    assert "resync" not in event
    assert len(store._listeners) == baseline + 1

    # Then one event per new revision.
    await store.async_apply([{"op": "set_diet", "value": "vegan"}], env.writer_user.id)
    msg = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert msg["id"] == sub_id
    assert msg["event"]["revision"] == 4
    assert [c["type"] for c in msg["event"]["changes"]] == ["diet"]

    # Unsubscribing removes the listener.
    resp = await _call(env.reader, {"type": "unsubscribe_events", "subscription": sub_id})
    assert resp["success"] is True
    assert len(store._listeners) == baseline

    # So does a connection closing mid-stream.
    client = await env.client_for(env.other_user)
    await client.send_json_auto_id({**sub, "after_revision": 0})
    assert (await client.receive_json(timeout=RECV_TIMEOUT))["success"] is True
    replay = (await client.receive_json(timeout=RECV_TIMEOUT))["event"]
    assert [c["revision"] for c in replay["changes"]] == [1, 2, 3, 4]
    assert len(store._listeners) == baseline + 1
    await client.close()
    await hass.async_block_till_done()
    assert len(store._listeners) == baseline


async def test_subscribe_resync_when_gap_too_old(hass, env, monkeypatch):
    from custom_components.home_kiosk import store as store_module

    monkeypatch.setattr(store_module, "CHANGE_LOG_SIZE", 2)
    store = env.store
    for value in ("jain", "vegan", "vegetarian"):
        await store.async_apply([{"op": "set_diet", "value": value}], env.writer_user.id)
    assert store.revision == 3

    async def first_event(payload):
        # Unsubscribes again: a connection may hold only 3 subscriptions.
        await env.reader.send_json_auto_id(payload)
        resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
        assert resp["success"] is True
        event = (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"]
        unsub = await _call(env.reader, {"type": "unsubscribe_events", "subscription": resp["id"]})
        assert unsub["success"] is True
        return event

    base = {"type": "home_kiosk/subscribe", "api_version": API}
    # Older than the kept log.
    assert await first_event({**base, "after_revision": 0, "epoch": store.epoch}) == {"resync": True}
    # Another epoch (from before a restart), or none at all.
    assert await first_event({**base, "after_revision": 3, "epoch": "f" * 32}) == {"resync": True}
    assert await first_event({**base, "after_revision": 3}) == {"resync": True}
    # Ahead of the server.
    assert await first_event({**base, "after_revision": 9, "epoch": store.epoch}) == {"resync": True}
    # Inside the log: a normal replay.
    event = await first_event({**base, "after_revision": 2, "epoch": store.epoch})
    assert event["revision"] == 3
    assert [c["value"] for c in event["changes"]] == ["vegetarian"]

    # Bad types are format errors, not 500s.
    for bad in ({"after_revision": "2"}, {"after_revision": -1}, {"after_revision": 1, "epoch": 5}):
        assert _err(await _call(env.reader, {**base, **bad})) == "invalid_format"


# --------------------------------------------------------------------------- admin only


async def test_admin_only_commands_refuse_non_admin(hass, env):
    device_id = new_id()
    _ok(await _register(env.writer, device_id))
    revision = env.store.revision
    options = dict(env.entry.options)
    admin_cmds = [
        {"type": "home_kiosk/rename_device", "device_id": device_id, "name": "Hall"},
        {"type": "home_kiosk/remove_device", "device_id": device_id},
        {"type": "home_kiosk/set_writers", "user_ids": [env.other_user.id]},
        {"type": "home_kiosk/sync_status"},
    ]
    for client in (env.writer, env.reader):
        for command in admin_cmds:
            assert _err(await _call(client, command)) == "unauthorized"
    assert env.store.revision == revision
    assert dict(env.entry.options) == options
    assert [d.name for d in env.store.devices] == ["Kiosk"]

    # Admins may.
    result = _ok(await _call(env.admin, admin_cmds[0]))
    assert result == {"revision": revision + 1}
    assert [d.name for d in env.store.devices] == ["Hall"]
    assert _err(await _call(env.admin, {**admin_cmds[0], "name": ""})) == "invalid_format"
    assert _err(await _call(env.admin, {**admin_cmds[0], "name": "x" * 41})) == "invalid_format"
    assert _err(await _call(env.admin, {**admin_cmds[0], "device_id": new_id()})) == "not_found"

    result = _ok(await _call(env.admin, admin_cmds[2]))
    assert result == {"user_ids": [env.other_user.id]}
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.other_user.id]
    # Unknown users, bad types and oversize lists are refused; options unchanged.
    assert _err(await _call(env.admin, {**admin_cmds[2], "user_ids": ["nobody"]})) == "not_found"
    assert _err(await _call(env.admin, {**admin_cmds[2], "user_ids": "x"})) == "invalid_format"
    assert _err(await _call(env.admin, {**admin_cmds[2], "user_ids": [1]})) == "invalid_format"
    resp = await _call(env.admin, {**admin_cmds[2], "user_ids": ["u"] * (const.MAX_WRITERS + 1)})
    assert _err(resp) == "limit_exceeded"
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.other_user.id]

    # Sync status: refused edits per user id, counts only.
    await env.store.async_apply([{"op": "set_diet", "value": "pizza"}], env.writer_user.id)
    status = _ok(await _call(env.admin, admin_cmds[3]))
    assert status == {"rejections": {env.writer_user.id: 1}}

    result = _ok(await _call(env.admin, admin_cmds[1]))
    assert result == {"revision": revision + 2}
    assert env.store.devices == ()
    assert _err(await _call(env.admin, admin_cmds[1])) == "not_found"


# --------------------------------------------------------------------------- formats and limits


async def test_schema_rejects_oversize_batches(hass, env):
    edit = {"op": "set_diet", "value": "jain"}
    too_many = [edit] * (const.MAX_EDITS_PER_APPLY + 1)
    # A non-writer is refused before the size is even looked at.
    resp = await _call(env.reader, {"type": "home_kiosk/apply", "api_version": API, "edits": too_many})
    assert _err(resp) == "unauthorized"
    resp = await _call(env.writer, {"type": "home_kiosk/apply", "api_version": API, "edits": too_many})
    assert _err(resp) == "limit_exceeded"
    items = [_catalogue_item(f"f{i}") for i in range(const.MAX_CATALOGUE + 1)]
    resp = await _call(
        env.writer, {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": items}
    )
    assert _err(resp) == "limit_exceeded"
    # Wrong types anywhere are format errors.
    bad_calls = [
        {"type": "home_kiosk/apply", "api_version": API, "edits": {"op": "set_diet"}},
        {"type": "home_kiosk/apply", "api_version": API},
        {"type": "home_kiosk/apply", "api_version": API, "edits": [], "extra": 1},
        {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": "holi"},
        {"type": "home_kiosk/snapshot", "api_version": API, "extra": SECRET_NAME},
        {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": new_id(),
            "settings": {f"k{i}": i for i in range(50)},
        },
    ]
    for payload in bad_calls:
        assert _err(await _call(env.writer, payload)) == "invalid_format"
    assert env.store.revision == 0
    assert dict(env.store.rejection_counts) == {}


async def test_errors_never_echo_input(hass, env, caplog):
    caplog.set_level(logging.DEBUG)
    payloads = [
        {"type": "home_kiosk/snapshot", "api_version": API, SECRET_NAME: SECRET_NAME},
        {"type": "home_kiosk/apply", "api_version": SECRET_NAME, "edits": []},
        {"type": "home_kiosk/apply", "api_version": API, "edits": SECRET_NAME},
        {"type": "home_kiosk/register", "api_version": API, "device_id": SECRET_NAME, "kind": "kiosk"},
        {
            "type": "home_kiosk/device_settings",
            "api_version": API,
            "device_id": new_id(),
            "settings": {"night_start": SECRET_NAME},
        },
        {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": 0, "epoch": SECRET_NAME * 9},
    ]
    for payload in payloads:
        resp = await _call(env.admin, payload)
        assert resp["success"] is False
        assert SECRET_NAME not in resp["error"]["message"]
    # Rejected edits report a short reason only.
    result = _ok(
        await _call(
            env.admin,
            {
                "type": "home_kiosk/apply",
                "api_version": API,
                "edits": [{"op": "upsert_date", "date": date_item(name=SECRET_NAME, month=13)}],
            },
        )
    )
    assert result["rejected"] == [{"index": 0, "reason": "invalid_month"}]
    assert SECRET_NAME not in caplog.text


async def test_not_loaded_is_not_found(hass, env):
    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()
    resp = await _call(env.admin, {"type": "home_kiosk/snapshot", "api_version": API})
    assert _err(resp) == "not_found"


async def test_owner_hidden_from_non_admin_events(hass, env):
    def sub(epoch=None):
        return {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": 0, "epoch": epoch}

    device_id = new_id()
    _ok(await _register(env.writer, device_id))
    epoch = env.store.epoch
    for client in (env.reader, env.admin):
        await client.send_json_auto_id(sub(epoch))
        assert (await client.receive_json(timeout=RECV_TIMEOUT))["success"] is True
    reader_replay = (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"]
    admin_replay = (await env.admin.receive_json(timeout=RECV_TIMEOUT))["event"]
    assert "owner_user_id" not in reader_replay["changes"][0]["device"]
    assert admin_replay["changes"][0]["device"]["owner_user_id"] == env.writer_user.id

    await env.store.async_rename_device(device_id, "Hall")
    reader_event = (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"]
    admin_event = (await env.admin.receive_json(timeout=RECV_TIMEOUT))["event"]
    assert reader_event["changes"][0]["device"]["name"] == "Hall"
    assert "owner_user_id" not in reader_event["changes"][0]["device"]
    assert admin_event["changes"][0]["device"]["owner_user_id"] == env.writer_user.id
    # The store's own record is untouched.
    assert env.store.get_device(device_id).owner_user_id == env.writer_user.id


async def test_subscriptions_capped_per_connection(hass, env):
    base = {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": 0}
    baseline = len(env.store._listeners)
    ids = []
    for _ in range(const.MAX_SUBSCRIPTIONS_PER_CONNECTION):
        await env.reader.send_json_auto_id(dict(base))
        resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
        assert resp["success"] is True
        ids.append(resp["id"])
        assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"] == {"resync": True}
    assert _err(await _call(env.reader, base)) == "limit_exceeded"
    assert len(env.store._listeners) == baseline + const.MAX_SUBSCRIPTIONS_PER_CONNECTION
    # Another connection has its own allowance.
    await env.other.send_json_auto_id(dict(base))
    assert (await env.other.receive_json(timeout=RECV_TIMEOUT))["success"] is True
    assert (await env.other.receive_json(timeout=RECV_TIMEOUT))["event"] == {"resync": True}
    # Unsubscribing frees a slot.
    assert (await _call(env.reader, {"type": "unsubscribe_events", "subscription": ids[0]}))["success"]
    await env.reader.send_json_auto_id(dict(base))
    assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["success"] is True


async def test_unload_ends_subscriptions(hass, env):
    store = env.store
    # Platform and hub entities listen to the store too: count only subscriptions on top of them.
    base = len(store._listeners)
    assert base >= 1
    sub = {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": 0, "epoch": store.epoch}
    await env.reader.send_json_auto_id(dict(sub))
    resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    sub_id = resp["id"]
    assert resp["success"] is True
    assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"] == {"revision": 0, "changes": []}
    assert len(store._listeners) == base + 1

    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()
    ended = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert ended["id"] == sub_id
    assert ended["event"] == {"resync": True, "ended": True}
    assert len(store._listeners) == 0
    # The subscription is gone from the connection too.
    resp = await _call(env.reader, {"type": "unsubscribe_events", "subscription": sub_id})
    assert _err(resp) == "not_found"

    # After a reload the client resubscribes with its old epoch and gets a resync.
    assert await hass.config_entries.async_setup(env.entry.entry_id)
    await hass.async_block_till_done()
    new_store = hass.data[DOMAIN][env.entry.entry_id]
    assert new_store is not store
    assert len(new_store._listeners) == base
    await env.reader.send_json_auto_id(dict(sub))
    assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["success"] is True
    assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["event"] == {"resync": True}
    assert len(new_store._listeners) == base + 1
    assert len(store._listeners) == 0


async def test_set_writers_refuses_the_tv_user(hass, env):
    tv = MockUser(name="Home Kiosk TV").add_to_hass(hass)
    hass.config_entries.async_update_entry(env.entry, data={const.CONF_TV_USER_ID: tv.id})
    options = dict(env.entry.options)

    for user_ids in ([tv.id], [env.other_user.id, tv.id]):
        resp = await _call(env.admin, {"type": "home_kiosk/set_writers", "user_ids": user_ids})
        assert _err(resp) == "tv_user_not_allowed"
        assert tv.id not in resp["error"]["message"]
    assert dict(env.entry.options) == options

    # The panel learns which user to leave out of its writer picker.
    result = _ok(await _call(env.admin, {"type": "home_kiosk/writers"}))
    assert result == {"user_ids": [env.writer_user.id], "tv_user_id": tv.id}
    # Other users are still fine.
    result = _ok(await _call(env.admin, {"type": "home_kiosk/set_writers", "user_ids": [env.other_user.id]}))
    assert result == {"user_ids": [env.other_user.id]}


def _details_call(device_id, **fields):
    return {"type": "home_kiosk/device_details", "api_version": API, "device_id": device_id, **fields}


async def test_device_details_own_device_admin_and_refusals(hass, env):
    device_id = new_id()
    _ok(await _register(env.reader, device_id))
    revision = env.store.revision

    # The device's own (non-writer) user: stored, and the answer is {}.
    result = _ok(
        await _call(
            env.reader,
            _details_call(device_id, manufacturer="Acme", model="Tab 10", os="Android 16", os_api=36),
        )
    )
    assert result == {}
    assert dict(env.store.get_device(device_id).details) == {
        "manufacturer": "Acme",
        "model": "Tab 10",
        "os": "Android 16",
        "os_api": 36,
    }
    assert env.store.revision == revision + 1

    # Invalid values and unknown fields are dropped, never refused.
    result = _ok(
        await _call(
            env.reader,
            _details_call(device_id, model="M" * 41, os=7, os_api=True),
        )
    )
    assert result == {}
    assert env.store.get_device(device_id).details["model"] == "Tab 10"
    # Unknown fields (a newer app, or anything identifying) are dropped too.
    result = _ok(
        await _call(env.reader, _details_call(device_id, serial="ABC", mac="00:00:5e:00:53:01"))
    )
    assert result == {}
    assert set(env.store.get_device(device_id).details) == {"manufacturer", "model", "os", "os_api"}

    # Another user, even a writer, may not report details for this device.
    assert _err(await _call(env.writer, _details_call(device_id, model="Other"))) == "unauthorized"
    assert _err(await _call(env.other, _details_call(device_id, model="Other"))) == "unauthorized"
    assert env.store.get_device(device_id).details["model"] == "Tab 10"

    # An admin may.
    _ok(await _call(env.admin, _details_call(device_id, model="Tab 11")))
    assert env.store.get_device(device_id).details["model"] == "Tab 11"

    # Unknown device, bad id, missing id, wrong API version.
    assert _err(await _call(env.reader, _details_call(new_id(), model="X"))) == "not_found"
    assert _err(await _call(env.reader, _details_call("not-a-uuid", model="X"))) == "invalid_format"
    resp = await _call(env.reader, {"type": "home_kiosk/device_details", "api_version": API})
    assert _err(resp) == "invalid_format"
    resp = await _call(
        env.reader, {**_details_call(device_id, model="X"), "api_version": API + 1}
    )
    assert _err(resp) == "api_version_mismatch"


async def test_device_details_reach_snapshot_and_device_registry(hass, env):
    device_id = new_id()
    _ok(await _register(env.writer, device_id, kind="tv", app_version="2.0"))
    await hass.async_block_till_done()
    dev_reg = dr.async_get(hass)
    ha_device = dev_reg.async_get_device_by_identifier((DOMAIN, device_id), env.entry.entry_id)
    # Nothing reported yet: the integration's own labels.
    assert (ha_device.manufacturer, ha_device.model, ha_device.hw_version) == ("Home Kiosk", "TV", None)
    assert ha_device.sw_version == "2.0"

    _ok(
        await _call(
            env.writer,
            _details_call(device_id, manufacturer="Acme", model="Stick 4K", os="Android TV 14", os_api=34),
        )
    )
    await hass.async_block_till_done()
    ha_device = dev_reg.async_get_device_by_identifier((DOMAIN, device_id), env.entry.entry_id)
    assert (ha_device.manufacturer, ha_device.model, ha_device.hw_version) == (
        "Acme",
        "Stick 4K",
        "Android TV 14",
    )
    assert ha_device.sw_version == "2.0"

    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    device = next(d for d in snap["devices"] if d["device_id"] == device_id)
    assert device["details"] == {
        "manufacturer": "Acme",
        "model": "Stick 4K",
        "os": "Android TV 14",
        "os_api": 34,
    }
    assert isinstance(device["registered_at"], str)
    assert "owner_user_id" not in device


async def test_publish_catalogue_with_art_kinds(hass, env):
    items = [
        {**_catalogue_item("muharram"), "art": "none"},
        {**_catalogue_item("diwali"), "art": "scene"},
        {**_catalogue_item("onam"), "art": "glitter"},
        _catalogue_item("holi"),
    ]
    _ok(await _call(env.writer, {"type": "home_kiosk/publish_catalogue", "api_version": API, "items": items}))
    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    arts = {item["id"]: item.get("art") for item in snap["catalogue"]}
    # Known kinds pass through; an unknown one is dropped (item kept); none given stays absent.
    assert arts == {"muharram": "none", "diwali": "scene", "onam": None, "holi": None}
    assert "art" not in next(i for i in snap["catalogue"] if i["id"] == "holi")


ANNOUNCE_TEXT = "Dinner is ready"


def _announce(text=ANNOUNCE_TEXT, targets="all", speak=False, duration_s=None):
    return {
        "type": "home_kiosk/announce",
        "api_version": API,
        "text": text,
        "targets": targets,
        "speak": speak,
        "duration_s": duration_s,
    }


async def test_announce_permissions_validation_and_limit(hass, env, caplog):
    caplog.set_level(logging.DEBUG)
    kiosk = new_id()
    _ok(await _register(env.reader, kiosk))
    revision = env.store.revision

    # Writers and admins only.
    assert _err(await _call(env.reader, _announce())) == "unauthorized"
    result = _ok(await _call(env.writer, _announce(speak=True, duration_s=300)))
    assert set(result) == {"id"}
    _ok(await _call(env.admin, _announce(targets=[kiosk])))
    # Announcements never touch the shared revision.
    assert env.store.revision == revision

    # Bad input is invalid_format; an unknown display is not_found.
    for bad in (
        _announce(text=""),
        _announce(text="x" * 201),
        _announce(targets=[]),
        _announce(targets="some"),
        _announce(speak="yes"),
        _announce(duration_s=0),
        _announce(duration_s=31 * 86400),
        {**_announce(), "colour": "red"},
    ):
        assert _err(await _call(env.writer, bad)) == "invalid_format"
    assert _err(await _call(env.writer, _announce(targets=[new_id()]))) == "not_found"

    # At most 20 active.
    for _ in range(18):
        _ok(await _call(env.writer, _announce()))
    assert _err(await _call(env.writer, _announce())) == "limit_exceeded"

    # The text is never logged.
    assert ANNOUNCE_TEXT not in caplog.text


async def test_announcements_reach_only_their_displays(hass, env):
    mine, other_kiosk = new_id(), new_id()
    _ok(await _register(env.reader, mine))
    _ok(await _register(env.other, other_kiosk))
    to_all = _ok(await _call(env.writer, _announce(text="For everyone")))["id"]
    to_other = _ok(await _call(env.writer, _announce(text="Only there", targets=[other_kiosk])))["id"]
    spoken = _ok(await _call(env.writer, _announce(text="Say it", targets=[mine], speak=True, duration_s=60)))["id"]

    snap = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API, "device_id": mine}))
    assert [a["id"] for a in snap["announcements"]] == [to_all, spoken]
    first = snap["announcements"][0]
    assert set(first) == {"id", "text", "speak", "created_at", "expires_at"}
    assert first["text"] == "For everyone" and first["speak"] is False and first["expires_at"] is None
    assert snap["announcements"][1]["speak"] is True and snap["announcements"][1]["expires_at"] is not None

    # Without device_id there is no announcements key (older apps see nothing new).
    plain = _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    assert "announcements" not in plain
    # Someone else's display, an unknown one, a bad id.
    snap_call = {"type": "home_kiosk/snapshot", "api_version": API}
    assert _err(await _call(env.reader, {**snap_call, "device_id": other_kiosk})) == "unauthorized"
    assert _err(await _call(env.reader, {**snap_call, "device_id": new_id()})) == "not_found"
    assert _err(await _call(env.reader, {**snap_call, "device_id": "nope"})) == "invalid_format"
    # An admin may look at any display.
    admin_view = _ok(await _call(env.admin, {**snap_call, "device_id": other_kiosk}))
    assert [a["id"] for a in admin_view["announcements"]] == [to_all, to_other]

    # The panel's list: targets and dismissals, never who sent it.
    overview = _ok(await _call(env.writer, {"type": "home_kiosk/announcements", "api_version": API}))
    assert [a["id"] for a in overview["announcements"]] == [to_all, to_other, spoken]
    assert overview["announcements"][1]["targets"] == [other_kiosk]
    assert all("created_by" not in a for a in overview["announcements"])
    assert _err(await _call(env.reader, {"type": "home_kiosk/announcements", "api_version": API})) == "unauthorized"


async def test_dismiss_and_cancel(hass, env):
    mine, other_kiosk = new_id(), new_id()
    _ok(await _register(env.reader, mine))
    _ok(await _register(env.other, other_kiosk))
    ann = _ok(await _call(env.writer, _announce()))["id"]
    only_other = _ok(await _call(env.writer, _announce(targets=[other_kiosk])))["id"]

    def dismiss(device_id, ann_id):
        return {
            "type": "home_kiosk/announcement_dismiss",
            "api_version": API,
            "device_id": device_id,
            "announcement_id": ann_id,
        }

    # Only the display's own user (or an admin) may dismiss for it.
    assert _err(await _call(env.writer, dismiss(mine, ann))) == "unauthorized"
    assert _ok(await _call(env.reader, dismiss(mine, ann))) == {}
    # Twice is fine.
    _ok(await _call(env.reader, dismiss(mine, ann)))
    # Not aimed at this display, or unknown: not_found.
    assert _err(await _call(env.reader, dismiss(mine, only_other))) == "not_found"
    assert _err(await _call(env.reader, dismiss(mine, new_id()))) == "not_found"

    snap_call = {"type": "home_kiosk/snapshot", "api_version": API}
    mine_view = _ok(await _call(env.reader, {**snap_call, "device_id": mine}))
    assert mine_view["announcements"] == []
    # Dismissed on one display only.
    other_view = _ok(await _call(env.other, {**snap_call, "device_id": other_kiosk}))
    assert [a["id"] for a in other_view["announcements"]] == [ann, only_other]
    overview = _ok(await _call(env.writer, {"type": "home_kiosk/announcements", "api_version": API}))
    assert overview["announcements"][0]["dismissed_by"] == [mine]

    cancel = {"type": "home_kiosk/announcement_cancel", "api_version": API, "announcement_id": ann}
    assert _err(await _call(env.reader, cancel)) == "unauthorized"
    assert _ok(await _call(env.writer, cancel)) == {}
    assert _err(await _call(env.writer, cancel)) == "not_found"
    other_view = _ok(await _call(env.other, {**snap_call, "device_id": other_kiosk}))
    assert [a["id"] for a in other_view["announcements"]] == [only_other]


async def test_subscribe_with_device_id_pushes_announcement_lists(hass, env):
    mine = new_id()
    _ok(await _register(env.reader, mine))
    revision = env.store.revision
    sub = {
        "type": "home_kiosk/subscribe",
        "api_version": API,
        "after_revision": revision,
        "epoch": env.store.epoch,
        "device_id": mine,
    }
    await env.reader.send_json_auto_id(sub)
    resp = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert resp["success"] is True
    replay = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert replay["event"] == {"revision": revision, "changes": []}
    # Then the display's current list, with no revision.
    first = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert first["event"] == {"announcements": []}

    ann = _ok(await _call(env.writer, _announce(text="Leaving in 5")))["id"]
    pushed = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert [a["id"] for a in pushed["event"]["announcements"]] == [ann]
    assert "revision" not in pushed["event"]

    # Dismissing on this display pushes the shorter list.
    await env.admin.send_json_auto_id(
        {"type": "home_kiosk/announcement_dismiss", "api_version": API, "device_id": mine, "announcement_id": ann}
    )
    pushed = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert pushed["event"] == {"announcements": []}
    assert (await env.admin.receive_json(timeout=RECV_TIMEOUT))["success"] is True

    # Someone else's display cannot be subscribed to.
    other_kiosk = new_id()
    _ok(await _register(env.other, other_kiosk))
    # (A fresh connection: the first one is still subscribed and gets that revision.)
    fresh = await env.client_for(env.reader_user)
    assert _err(await _call(fresh, {**sub, "device_id": other_kiosk})) == "unauthorized"


async def test_announcement_expiry_and_removed_display(hass, env, freezer):
    freezer.move_to("2026-12-17 10:00:00+00:00")
    mine, gone = new_id(), new_id()
    _ok(await _register(env.reader, mine))
    _ok(await _register(env.admin, gone))
    short = _ok(await _call(env.writer, _announce(duration_s=300)))["id"]
    lasting = _ok(await _call(env.writer, _announce(targets=[mine, gone])))["id"]
    only_gone = _ok(await _call(env.writer, _announce(targets=[gone])))["id"]

    seen: list[list[str]] = []
    env.store.announcements.add_listener(
        lambda: seen.append([a["id"] for a in env.store.announcements.overview()])
    )

    freezer.move_to("2026-12-17 10:05:01+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert short not in [a["id"] for a in env.store.announcements.overview()]
    assert seen and short not in seen[-1]

    # Removing a display drops it from targets; one left with no target ends.
    await env.store.async_remove_device(gone)
    overview = env.store.announcements.overview()
    assert [a["id"] for a in overview] == [lasting]
    assert overview[0]["targets"] == [mine]
    assert only_gone not in seen[-1]


async def test_subscription_stops_announcements_for_a_removed_display(hass, env):
    mine = new_id()
    _ok(await _register(env.reader, mine))
    _ok(await _call(env.writer, _announce(text="Hello")))
    sub = {
        "type": "home_kiosk/subscribe",
        "api_version": API,
        "after_revision": env.store.revision,
        "epoch": env.store.epoch,
        "device_id": mine,
    }
    await env.reader.send_json_auto_id(sub)
    assert (await env.reader.receive_json(timeout=RECV_TIMEOUT))["success"] is True
    await env.reader.receive_json(timeout=RECV_TIMEOUT)  # replay
    first = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert len(first["event"]["announcements"]) == 1

    await env.store.async_remove_device(mine)
    await hass.async_block_till_done()
    removal = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert "changes" in removal["event"]
    emptied = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert emptied["event"] == {"announcements": []}

    # Later announcements no longer reach it; the next message is the next revision.
    _ok(await _call(env.writer, _announce(text="After removal")))
    await env.store.async_apply(
        [{"op": "set_diet", "value": "vegan"}], env.writer_user.id
    )
    nxt = await env.reader.receive_json(timeout=RECV_TIMEOUT)
    assert "changes" in nxt["event"]


def _animations_call(tv_id, settings, **extra):
    return {
        "type": "home_kiosk/device_settings",
        "api_version": API,
        "device_id": tv_id,
        "settings": settings,
        **extra,
    }


async def _tv_client(hass, hass_ws_client, user, store, tv_id):
    """A client whose refresh token is the one stored for this TV at pairing."""
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    store.set_paired_token(tv_id, refresh.id)
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def test_register_lists_the_animations_feature(hass, env):
    result = _ok(await _register(env.reader, new_id(), kind="tv"))
    assert "animations" in result["features"]
    # Never stored: the key is absent, so the TV can tell "never set" from "off".
    assert "animations" not in result["settings"]


async def test_paired_tv_sets_only_its_own_animations(hass, hass_ws_client, env):
    tv_id, other_tv = new_id(), new_id()
    _ok(await _register(env.reader, tv_id, kind="tv"))
    _ok(await _register(env.reader, other_tv, kind="tv"))
    tv = await _tv_client(hass, hass_ws_client, env.reader_user, env.store, tv_id)
    revision = env.store.revision

    for value in (True, False):
        before = env.store.revision
        assert _ok(await _call(tv, _animations_call(tv_id, {"animations": value}))) == {"revision": before + 1}
        assert env.store.get_device(tv_id).settings["animations"] is value
    # Another TV's record (the same shared TV user owns it) is refused, and nothing changes there.
    assert _err(await _call(tv, _animations_call(other_tv, {"animations": True}))) == "unauthorized"
    assert "animations" not in env.store.get_device(other_tv).settings
    # No other key, mixed or empty, and no non-boolean.
    for settings in (
        {"weather_entity": "weather.garden"},
        {"background_style": "AURORA"},
        {"clock_style": "LUMINOUS"},
        {"animations": True, "clock_style": "LUMINOUS"},
        {},
    ):
        assert _err(await _call(tv, _animations_call(tv_id, settings))) == "invalid_format"
    for bad in (1, 0, "true", None, [], {}):
        assert _err(await _call(tv, _animations_call(tv_id, {"animations": bad}))) == "invalid_format"
    assert env.store.get_device(tv_id).settings["weather_entity"] == "weather.home"
    assert env.store.get_device(tv_id).settings["animations"] is False


async def test_unpaired_tv_user_and_a_kiosk_cannot_use_the_animations_write(hass, env):
    tv_id, kiosk_id = new_id(), new_id()
    _ok(await _register(env.reader, tv_id, kind="tv"))
    _ok(await _register(env.reader, kiosk_id, kind="kiosk"))
    # The TV's user owns the record, but this connection's token was not minted for it.
    assert _err(await _call(env.reader, _animations_call(tv_id, {"animations": True}))) == "unauthorized"
    assert "animations" not in env.store.get_device(tv_id).settings
    # The refusal is an ordinary error: the same connection still reads afterwards.
    assert _ok(await _call(env.reader, {"type": "home_kiosk/snapshot", "api_version": API}))
    # A kiosk has no such setting, for its own user or an admin.
    assert _err(await _call(env.reader, _animations_call(kiosk_id, {"animations": True}))) == "invalid_format"
    assert _err(await _call(env.admin, _animations_call(kiosk_id, {"animations": True}))) == "invalid_format"
    # Someone else's user never reaches the record at all.
    assert _err(await _call(env.other, _animations_call(tv_id, {"animations": True}))) == "unauthorized"
    # An admin may set it (the panel's switch).
    assert _ok(await _call(env.admin, _animations_call(tv_id, {"animations": True})))
    assert env.store.get_device(tv_id).settings["animations"] is True


async def test_tv_hand_over_stores_once_and_the_stored_value_wins(hass, hass_ws_client, env):
    tv_id = new_id()
    _ok(await _register(env.reader, tv_id, kind="tv"))
    tv = await _tv_client(hass, hass_ws_client, env.reader_user, env.store, tv_id)

    first = _ok(await _call(tv, _animations_call(tv_id, {"animations": True}, if_unset=True)))
    assert first["applied"] is True
    assert env.store.get_device(tv_id).settings["animations"] is True
    revision = env.store.revision
    # The panel set Off in between: the TV's later first-value write is skipped, not an error.
    _ok(await _call(env.admin, _animations_call(tv_id, {"animations": False})))
    skipped = _ok(await _call(tv, _animations_call(tv_id, {"animations": True}, if_unset=True)))
    assert skipped == {"revision": revision + 1, "applied": False}
    assert env.store.get_device(tv_id).settings["animations"] is False
    # The marker must be a real boolean, and without it the answer keeps its old shape.
    assert _err(await _call(tv, _animations_call(tv_id, {"animations": True}, if_unset="yes"))) == "invalid_format"
    assert "applied" not in _ok(await _call(tv, _animations_call(tv_id, {"animations": True})))


async def test_animations_change_reaches_every_subscriber_including_the_writer(hass, hass_ws_client, env):
    tv_id = new_id()
    _ok(await _register(env.reader, tv_id, kind="tv"))
    tv = await _tv_client(hass, hass_ws_client, env.reader_user, env.store, tv_id)
    await tv.send_json_auto_id(
        {"type": "home_kiosk/subscribe", "api_version": API, "after_revision": env.store.revision, "epoch": env.store.epoch}
    )
    assert (await tv.receive_json(timeout=RECV_TIMEOUT))["success"]
    await tv.receive_json(timeout=RECV_TIMEOUT)  # replay
    # The panel (admin) changes it; the TV hears it.
    _ok(await _call(env.admin, _animations_call(tv_id, {"animations": True})))
    event = await tv.receive_json(timeout=RECV_TIMEOUT)
    device = next(c["device"] for c in event["event"]["changes"] if c["type"] == "device")
    assert device["settings"]["animations"] is True
