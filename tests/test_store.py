"""Tests for KioskStore: apply, tombstones, revisions, devices and persistence."""

from __future__ import annotations

from datetime import timedelta

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.home_kiosk import const
from custom_components.home_kiosk.store import KioskStore, KioskStoreError

from .common import date_item, new_id

WRITER = "user-asha"
OTHER = "user-ravi"


async def _store(hass: HomeAssistant) -> KioskStore:
    store = KioskStore(hass)
    await store.async_load()
    return store


def _dates(store: KioskStore) -> dict:
    return {d["id"]: d for d in store.snapshot()["family_dates"]}


def _upsert(**overrides) -> dict:
    return {"op": const.OP_UPSERT_DATE, "date": date_item(**overrides)}


async def _flush_save(hass: HomeAssistant, freezer) -> None:
    """Move the (frozen) clock past the 1 s save delay so the Store writes."""
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_apply_stamps_server_time_and_bumps_revision(hass, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    assert store.revision == 0

    result = await store.async_apply(
        [_upsert(updated_at="2001-01-01T00:00:00+00:00")], WRITER
    )

    assert result.rejected == []
    assert result.revision == 1
    assert store.revision == 1
    saved = _dates(store)[date_item()["id"]]
    assert saved["updated_at"] == "2026-12-16T08:00:00+00:00"
    assert saved["name"] == "Asha"
    assert saved["deleted"] is False

    # One apply of several edits is one revision.
    result = await store.async_apply(
        [
            {"op": const.OP_SET_DIET, "value": "jain"},
            {"op": const.OP_SET_TOGGLE, "scope": "festival", "id": "diwali", "on": False},
        ],
        WRITER,
    )
    assert result.revision == 2
    assert store.snapshot()["diet"]["value"] == "jain"
    assert store.snapshot()["api_version"] == const.API_VERSION == 1


async def test_last_change_wins(hass, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    await store.async_apply([_upsert(name="Asha", day=12)], WRITER)

    # A later edit carries an older client time; it still wins, stamped with HA time.
    freezer.move_to("2026-12-16T09:00:00+00:00")
    await store.async_apply(
        [_upsert(name="Asha K", day=13, updated_at="1999-01-01T00:00:00+00:00")], OTHER
    )
    saved = _dates(store)[date_item()["id"]]
    assert (saved["name"], saved["day"]) == ("Asha K", 13)
    assert saved["updated_at"] == "2026-12-16T09:00:00+00:00"

    # A delete after the edit wins too, and a later upsert brings it back.
    freezer.move_to("2026-12-16T10:00:00+00:00")
    await store.async_apply([{"op": const.OP_DELETE_DATE, "id": date_item()["id"]}], WRITER)
    assert _dates(store)[date_item()["id"]]["deleted"] is True
    freezer.move_to("2026-12-16T11:00:00+00:00")
    await store.async_apply([_upsert(name="Asha")], OTHER)
    saved = _dates(store)[date_item()["id"]]
    assert saved["deleted"] is False
    assert saved["name"] == "Asha"

    # Toggles: the last set wins and carries its own server time.
    await store.async_apply(
        [{"op": const.OP_SET_TOGGLE, "scope": "holiday", "id": "republic_day", "on": True}],
        WRITER,
    )
    freezer.move_to("2026-12-16T12:00:00+00:00")
    await store.async_apply(
        [{"op": const.OP_SET_TOGGLE, "scope": "holiday", "id": "republic_day", "on": False}],
        OTHER,
    )
    toggle = store.snapshot()["toggles"]["holiday"]["republic_day"]
    assert toggle == {"on": False, "updated_at": "2026-12-16T12:00:00+00:00"}


async def test_delete_is_tombstone_then_purged_after_30_days(hass, freezer):
    freezer.move_to("2026-12-01T08:00:00+00:00")
    store = await _store(hass)
    asha, ravi = new_id(), new_id()
    await store.async_apply([_upsert(id=asha), _upsert(id=ravi, name="Ravi")], WRITER)
    result = await store.async_apply([{"op": const.OP_DELETE_DATE, "id": asha}], WRITER)
    assert result.rejected == []
    assert result.revision == 2

    tomb = _dates(store)[asha]
    assert tomb["deleted"] is True
    assert tomb["updated_at"] == "2026-12-01T08:00:00+00:00"
    # The tombstone travels in the change log so offline devices learn of it.
    assert any(
        c["type"] == "family_date" and c["item"]["id"] == asha and c["item"]["deleted"]
        for c in store.changes_since(1, store.epoch)
    )

    # Deleting again, or deleting an id that is already gone, is a harmless no-op.
    result = await store.async_apply(
        [{"op": const.OP_DELETE_DATE, "id": asha}, {"op": const.OP_DELETE_DATE, "id": new_id()}],
        WRITER,
    )
    assert result.rejected == []
    assert result.revision == 2

    # Day 29: still kept.
    store.purge_tombstones(dt_util.parse_datetime("2026-12-30T08:00:00+00:00"))
    assert asha in _dates(store)
    # Past 30 days: gone; the live date stays.
    store.purge_tombstones(dt_util.parse_datetime("2026-12-31T08:00:01+00:00"))
    assert asha not in _dates(store)
    assert ravi in _dates(store)


async def test_purge_runs_on_load(hass, hass_storage, freezer):
    freezer.move_to("2026-11-01T08:00:00+00:00")
    store = await _store(hass)
    asha = new_id()
    await store.async_apply([_upsert(id=asha)], WRITER)
    await store.async_apply([{"op": const.OP_DELETE_DATE, "id": asha}], WRITER)
    await _flush_save(hass, freezer)

    freezer.move_to("2026-12-16T08:00:00+00:00")
    reloaded = await _store(hass)
    assert asha not in _dates(reloaded)


async def test_apply_rejects_bad_items_keeps_good(hass):
    store = await _store(hass)
    good_id = new_id()
    result = await store.async_apply(
        [
            _upsert(id=good_id, name="Ravi"),
            _upsert(id=new_id(), month=4, day=31),
            {"op": "explode"},
            {"op": const.OP_SET_TOGGLE, "scope": "festival", "id": "Bad Id!", "on": True},
            {"op": const.OP_SET_TOGGLE, "scope": "art_all", "on": False},
            {"op": const.OP_SET_DIET, "value": "carnivore"},
            "not a dict",
        ],
        WRITER,
    )

    assert [r["index"] for r in result.rejected] == [1, 2, 3, 5, 6]
    for item in result.rejected:
        assert isinstance(item["reason"], str)
        assert 0 < len(item["reason"]) <= 40
    assert good_id in _dates(store)
    assert store.snapshot()["toggles"]["art_all"]["on"] is False
    assert store.snapshot()["diet"]["value"] == const.DEFAULT_DIET
    assert result.revision == 1

    # Nothing accepted: no revision bump.
    result = await store.async_apply([{"op": const.OP_SET_DIET, "value": "x"}], WRITER)
    assert result.revision == 1
    assert len(result.rejected) == 1


async def test_rejection_counts_per_user_persisted(hass, hass_storage, freezer):
    store = await _store(hass)
    assert store.rejection_counts == {}
    await store.async_apply(
        [_upsert(day=31, month=4), _upsert(id=new_id()), {"op": "explode"}], WRITER
    )
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "x"}], WRITER)
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "vegan"}], OTHER)
    assert store.rejection_counts == {WRITER: 3}

    await _flush_save(hass, freezer)
    saved = hass_storage[const.STORAGE_KEY]["data"]
    assert saved["rejections"] == {WRITER: 3}
    # Only counts are kept: the rejected content is not stored anywhere.
    assert "explode" not in str(saved)

    reloaded = await _store(hass)
    assert reloaded.rejection_counts == {WRITER: 3}


async def test_limits_500_dates_100_edits(hass):
    store = await _store(hass)

    too_many = [_upsert(id=new_id()) for _ in range(101)]
    with pytest.raises(vol.Invalid):
        await store.async_apply(too_many, WRITER)
    assert store.revision == 0
    assert _dates(store) == {}

    for _ in range(5):
        result = await store.async_apply([_upsert(id=new_id()) for _ in range(100)], WRITER)
        assert result.rejected == []
    assert len(_dates(store)) == 500

    extra = new_id()
    result = await store.async_apply([_upsert(id=extra)], WRITER)
    assert result.rejected == [{"index": 0, "reason": "too_many_dates"}]
    assert extra not in _dates(store)

    # Editing an existing date is still allowed at the limit.
    existing = next(iter(_dates(store)))
    result = await store.async_apply([_upsert(id=existing, name="Ravi")], WRITER)
    assert result.rejected == []

    # A tombstone frees a slot.
    await store.async_apply([{"op": const.OP_DELETE_DATE, "id": existing}], WRITER)
    result = await store.async_apply([_upsert(id=extra)], WRITER)
    assert result.rejected == []


async def test_changes_since_and_gap_returns_none(hass):
    store = await _store(hass)
    assert store.changes_since(0, store.epoch) == []

    asha = new_id()
    await store.async_apply([_upsert(id=asha)], WRITER)
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "vegan"}], WRITER)

    changes = store.changes_since(0, store.epoch)
    assert [c["revision"] for c in changes] == [1, 2]
    assert changes[0]["type"] == "family_date"
    assert changes[0]["item"]["id"] == asha
    assert changes[1] == {
        "revision": 2,
        "type": "diet",
        "value": "vegan",
        "updated_at": changes[1]["updated_at"],
    }
    assert store.changes_since(1, store.epoch) == changes[1:]
    assert store.changes_since(2, store.epoch) == []
    # A revision from the future (e.g. after a storage reset) needs a snapshot.
    assert store.changes_since(3, store.epoch) is None
    assert store.changes_since(-1, store.epoch) is None

    # Changes are copies: mutating them never touches the store.
    changes[0]["item"]["name"] = "Changed"
    assert _dates(store)[asha]["name"] == "Asha"

    # Push the log past 1,000 records: the oldest revisions fall off.
    ids = [new_id() for _ in range(100)]
    for _ in range(11):
        await store.async_apply([_upsert(id=i) for i in ids], WRITER)
    assert store.changes_since(0, store.epoch) is None
    assert store.changes_since(1, store.epoch) is None
    latest = store.changes_since(store.revision - 1, store.epoch)
    assert len(latest) == 100


async def test_saved_and_reloaded(hass, hass_storage, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    device = await store.async_register(new_id(), "kiosk", "1.4.0")
    await store.async_apply(
        [
            _upsert(),
            {"op": const.OP_SET_DIET, "value": "vegetarian"},
            {"op": const.OP_SET_TOGGLE, "scope": "art", "id": "holi", "on": False},
        ],
        WRITER,
    )
    await store.async_publish_catalogue(
        [{"id": "holi", "kind": "festival", "label_en": "Holi", "label_hi": "होली", "default_on": True}]
    )
    await store.async_set_device_settings(device.device_id, {"mic_corner": "LEFT"})

    # Saving is delayed, not immediate.
    assert const.STORAGE_KEY not in hass_storage
    await _flush_save(hass, freezer)
    saved = hass_storage[const.STORAGE_KEY]
    assert saved["version"] == const.STORAGE_VERSION == 1
    assert "changes" not in saved["data"]

    reloaded = await _store(hass)
    assert reloaded.revision == store.revision
    before, after = store.snapshot(), reloaded.snapshot()
    # A fresh epoch on every load; everything else is the same.
    assert before.pop("epoch") == store.epoch
    assert after.pop("epoch") == reloaded.epoch
    assert reloaded.epoch != store.epoch
    assert after == before
    # A client from before the restart always takes a snapshot, even at the same revision.
    assert reloaded.changes_since(store.revision, store.epoch) is None
    # The change log is memory only: anything before the restart needs a snapshot.
    assert reloaded.changes_since(store.revision, reloaded.epoch) == []
    assert reloaded.changes_since(store.revision - 1, reloaded.epoch) is None


async def test_register_creates_then_updates_last_seen(hass, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    kiosk_id = new_id()

    device = await store.async_register(kiosk_id, "kiosk", "1.4.0")
    assert device.device_id == kiosk_id
    assert device.kind == "kiosk"
    assert device.name == "Kiosk"
    assert device.settings == const.KIOSK_DEFAULTS
    assert device.last_seen == "2026-12-16T08:00:00+00:00"
    assert device.app_version == "1.4.0"
    first_revision = store.revision
    assert first_revision == 1

    freezer.move_to("2026-12-16T09:30:00+00:00")
    await store.async_set_device_settings(kiosk_id, {"voice_enabled": True})
    assert store.revision == 2
    again = await store.async_register(kiosk_id, "kiosk", "1.5.0")
    # A version change is a real change: one bump.
    assert store.revision == 3
    assert again.name == "Kiosk"
    assert again.settings["voice_enabled"] is True
    assert again.last_seen == "2026-12-16T09:30:00+00:00"
    assert again.app_version == "1.5.0"
    assert len(store.snapshot()["devices"]) == 1

    # A known id cannot change kind.
    with pytest.raises(KioskStoreError):
        await store.async_register(kiosk_id, "tv", "1.5.0")
    with pytest.raises(vol.Invalid):
        await store.async_register("not-a-uuid", "kiosk", "1.0")
    with pytest.raises(vol.Invalid):
        await store.async_register(new_id(), "toaster", "1.0")

    # Settings: own unknown keys and bad values are refused, nothing changes.
    before = store.revision
    with pytest.raises(vol.Invalid):
        await store.async_set_device_settings(kiosk_id, {"mic_corner": "TOP"})
    with pytest.raises(KioskStoreError):
        await store.async_set_device_settings(new_id(), {"mic_corner": "LEFT"})
    assert store.revision == before

    # Rename and remove.
    rev = await store.async_rename_device(kiosk_id, "Counter")
    assert rev == before + 1
    with pytest.raises(vol.Invalid):
        await store.async_rename_device(kiosk_id, "K" * 41)
    with pytest.raises(vol.Invalid):
        await store.async_rename_device(kiosk_id, "")
    rev = await store.async_remove_device(kiosk_id)
    assert rev == before + 2
    assert store.snapshot()["devices"] == []
    assert store.changes_since(before + 1, store.epoch)[-1] == {
        "revision": before + 2,
        "type": "device_removed",
        "device_id": kiosk_id,
    }
    with pytest.raises(KioskStoreError):
        await store.async_remove_device(kiosk_id)


async def test_device_default_names_unique(hass):
    store = await _store(hass)
    names = [(await store.async_register(new_id(), "kiosk", None)).name for _ in range(3)]
    assert names == ["Kiosk", "Kiosk 2", "Kiosk 3"]
    tvs = [(await store.async_register(new_id(), "tv", "0.1")).name for _ in range(2)]
    assert tvs == ["Living room TV", "Living room TV 2"]
    tv = next(d for d in store.snapshot()["devices"] if d["name"] == "Living room TV")
    assert tv["settings"] == dict(const.TV_DEFAULTS) == {
        "background_style": "ATMOSPHERIC",
        "weather_entity": "weather.home",
        "clock_style": "GLASS",
    }

    # A freed name is reused.
    kiosk = next(d for d in store.snapshot()["devices"] if d["name"] == "Kiosk")
    await store.async_remove_device(kiosk["device_id"])
    assert (await store.async_register(new_id(), "kiosk", None)).name == "Kiosk"

    # At most 20 devices.
    while len(store.snapshot()["devices"]) < const.MAX_DEVICES:
        await store.async_register(new_id(), "tv", None)
    with pytest.raises(KioskStoreError):
        await store.async_register(new_id(), "kiosk", None)


async def test_catalogue_publish_replaces_list_keeps_toggles(hass):
    store = await _store(hass)
    first = [
        {"id": "diwali", "kind": "festival", "label_en": "Diwali", "label_hi": "दीवाली", "default_on": True},
        {"id": "holi", "kind": "festival", "label_en": "Holi", "label_hi": "होली", "default_on": True},
        {"id": "republic_day", "kind": "holiday", "label_en": "Republic Day", "label_hi": "गणतंत्र दिवस", "default_on": False},
    ]
    rev = await store.async_publish_catalogue(first)
    assert rev == 1
    await store.async_apply(
        [{"op": const.OP_SET_TOGGLE, "scope": "festival", "id": "holi", "on": False}], WRITER
    )

    # The same list again changes nothing.
    assert await store.async_publish_catalogue(first) == 2
    assert store.revision == 2

    second = [first[0], first[2]]
    rev = await store.async_publish_catalogue(second)
    assert rev == 3
    snap = store.snapshot()
    assert [c["id"] for c in snap["catalogue"]] == ["diwali", "republic_day"]
    # The dropped id keeps its toggle in case it returns.
    assert snap["toggles"]["festival"]["holi"]["on"] is False
    assert store.changes_since(2, store.epoch) == [
        {"revision": 3, "type": "catalogue", "items": second}
    ]

    # The whole list is refused on any bad item, and nothing changes.
    for bad in (
        [{**first[0], "id": "Diwali"}],
        [{**first[0], "kind": "art"}],
        [{**first[0], "default_on": "yes"}],
        [{**first[0], "label_en": ""}],
        [first[0], first[0]],
        [
            {"id": f"f{i}", "kind": "festival", "label_en": "F", "label_hi": "F", "default_on": True}
            for i in range(const.MAX_CATALOGUE + 1)
        ],
    ):
        with pytest.raises(vol.Invalid):
            await store.async_publish_catalogue(bad)
    assert store.revision == 3


async def test_listeners_called_and_removed(hass):
    store = await _store(hass)
    calls = []
    remove = store.async_add_listener(lambda: calls.append(store.revision))
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "vegan"}], WRITER)
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "x"}], WRITER)
    assert calls == [1]
    remove()
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "jain"}], WRITER)
    assert calls == [1]


async def test_data_views_are_read_only(hass):
    store = await _store(hass)
    await store.async_apply([_upsert()], WRITER)
    with pytest.raises(TypeError):
        store.data["revision"] = 99
    snap = store.snapshot()
    snap["family_dates"][0]["name"] = "Changed"
    assert _dates(store)[date_item()["id"]]["name"] == "Asha"
    assert store.data["revision"] == 1


async def test_register_is_a_heartbeat(hass, hass_storage, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    calls = []
    store.async_add_listener(lambda: calls.append(store.revision))
    kiosk_id = new_id()

    # New device: one bump.
    await store.async_register(kiosk_id, "kiosk", "1.4.0")
    assert store.revision == 1
    assert len(store.changes_since(0, store.epoch)) == 1

    # Reconnects with the same version: last_seen moves, the revision and log do not.
    for minutes in (1, 2, 3):
        freezer.move_to(f"2026-12-16T08:0{minutes}:00+00:00")
        device = await store.async_register(kiosk_id, "kiosk", "1.4.0")
        assert device.last_seen == f"2026-12-16T08:0{minutes}:00+00:00"
    assert store.revision == 1
    assert len(store.changes_since(0, store.epoch)) == 1
    assert calls == [1]
    assert store.snapshot()["devices"][0]["last_seen"] == "2026-12-16T08:03:00+00:00"

    # last_seen is still saved.
    await _flush_save(hass, freezer)
    saved = hass_storage[const.STORAGE_KEY]["data"]
    assert saved["devices"][0]["last_seen"] == "2026-12-16T08:03:00+00:00"
    assert saved["revision"] == 1

    # A None version never overwrites a known one, and is not a change.
    device = await store.async_register(kiosk_id, "kiosk", None)
    assert device.app_version == "1.4.0"
    assert store.revision == 1

    # A version change bumps once.
    device = await store.async_register(kiosk_id, "kiosk", "1.5.0")
    assert device.app_version == "1.5.0"
    assert store.revision == 2
    assert calls == [1, 2]
    assert store.changes_since(1, store.epoch)[0]["device"]["app_version"] == "1.5.0"


async def test_epoch_changes_on_reload(hass, freezer):
    store = await _store(hass)
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "vegan"}], WRITER)
    assert isinstance(store.epoch, str) and len(store.epoch) >= 16
    assert store.snapshot()["epoch"] == store.epoch
    assert store.changes_since(0, store.epoch) is not None
    assert store.changes_since(0, "some-other-epoch") is None
    assert store.changes_since(0, None) is None

    await _flush_save(hass, freezer)
    reloaded = await _store(hass)
    assert reloaded.revision == 1
    assert reloaded.epoch != store.epoch
    assert reloaded.changes_since(1, store.epoch) is None
    assert reloaded.changes_since(1, reloaded.epoch) == []


async def test_changes_since_rejects_non_int_revision(hass):
    store = await _store(hass)
    for bad in ("1", 1.0, None, True):
        with pytest.raises(ValueError):
            store.changes_since(bad, store.epoch)


async def test_log_floor_boundary_and_partial_eviction(hass):
    store = await _store(hass)
    ids = [new_id() for _ in range(100)]
    # Revisions 1..10, 100 records each: exactly 1,000, nothing evicted yet.
    for _ in range(10):
        await store.async_apply([_upsert(id=i) for i in ids], WRITER)
    assert len(store.changes_since(0, store.epoch)) == 1000

    # Revision 11 evicts all of revision 1: the floor is 1.
    await store.async_apply([_upsert(id=i) for i in ids], WRITER)
    assert store.changes_since(0, store.epoch) is None
    at_floor = store.changes_since(1, store.epoch)
    assert len(at_floor) == 1000
    assert at_floor[0]["revision"] == 2

    # Revision 12 (50 records) evicts half of revision 2: a client at 1 would miss some.
    await store.async_apply([_upsert(id=i) for i in ids[:50]], WRITER)
    assert store.changes_since(1, store.epoch) is None
    at_floor = store.changes_since(2, store.epoch)
    assert len(at_floor) == 950
    assert {c["revision"] for c in at_floor} == set(range(3, 13))


async def test_toggle_cap_300_per_scope(hass):
    store = await _store(hass)
    for start in (0, 100, 200):
        result = await store.async_apply(
            [
                {"op": const.OP_SET_TOGGLE, "scope": "festival", "id": f"f{i}", "on": True}
                for i in range(start, start + 100)
            ],
            WRITER,
        )
        assert result.rejected == []
    result = await store.async_apply(
        [
            {"op": const.OP_SET_TOGGLE, "scope": "festival", "id": "f300", "on": True},
            {"op": const.OP_SET_TOGGLE, "scope": "festival", "id": "f0", "on": False},
            {"op": const.OP_SET_TOGGLE, "scope": "holiday", "id": "f300", "on": True},
        ],
        WRITER,
    )
    assert result.rejected == [{"index": 0, "reason": "too_many_toggles"}]
    toggles = store.snapshot()["toggles"]
    assert "f300" not in toggles["festival"]
    assert toggles["festival"]["f0"]["on"] is False
    assert toggles["holiday"]["f300"]["on"] is True


async def test_apply_refuses_deleted_flag_unknown_fields_and_non_list(hass):
    store = await _store(hass)
    result = await store.async_apply(
        [
            _upsert(deleted=True),
            {**_upsert(), "extra": 1},
            _upsert(colour="red"),
            {"op": const.OP_SET_TOGGLE, "scope": "art", "id": "holi", "on": True, "x": 1},
            {"op": const.OP_SET_DIET, "value": "vegan", "x": 1},
        ],
        WRITER,
    )
    assert result.rejected == [
        {"index": 0, "reason": "invalid_deleted"},
        {"index": 1, "reason": "unknown_field"},
        {"index": 2, "reason": "unknown_field"},
        {"index": 3, "reason": "unknown_field"},
        {"index": 4, "reason": "unknown_field"},
    ]
    assert store.revision == 0

    for bad in ({"op": const.OP_SET_DIET, "value": "vegan"}, None, "edits"):
        with pytest.raises(vol.Invalid) as err:
            await store.async_apply(bad, WRITER)
        assert str(err.value) == "invalid_edits"
    assert store.revision == 0


async def test_stored_dates_capped_at_1000_with_tombstones(hass):
    store = await _store(hass)
    # 500 live, then delete them all and add 500 more: 1,000 stored.
    first = [new_id() for _ in range(500)]
    for chunk in range(5):
        await store.async_apply([_upsert(id=i) for i in first[chunk * 100:(chunk + 1) * 100]], WRITER)
    for chunk in range(5):
        await store.async_apply(
            [{"op": const.OP_DELETE_DATE, "id": i} for i in first[chunk * 100:(chunk + 1) * 100]],
            WRITER,
        )
    for _ in range(5):
        result = await store.async_apply([_upsert(id=new_id()) for _ in range(100)], WRITER)
        assert result.rejected == []
    assert len(store.family_dates) == 1000

    # A delete frees a live slot, but the tombstone still counts toward 1,000.
    live = next(d.id for d in store.family_dates if not d.deleted)
    await store.async_apply([{"op": const.OP_DELETE_DATE, "id": live}], WRITER)
    result = await store.async_apply([_upsert(id=new_id())], WRITER)
    assert result.rejected == [{"index": 0, "reason": "limit_exceeded"}]
    assert len(store.family_dates) == 1000

    # Reviving a tombstone does not add a row, so it is allowed.
    result = await store.async_apply([_upsert(id=first[0])], WRITER)
    assert result.rejected == []


async def test_purge_exact_30_day_boundary(hass, freezer):
    freezer.move_to("2026-12-01T08:00:00+00:00")
    store = await _store(hass)
    asha = new_id()
    await store.async_apply([_upsert(id=asha)], WRITER)
    await store.async_apply([{"op": const.OP_DELETE_DATE, "id": asha}], WRITER)

    exactly = dt_util.parse_datetime("2026-12-31T08:00:00+00:00")
    assert store.purge_tombstones(exactly) == 0
    assert asha in _dates(store)
    assert store.purge_tombstones(exactly + timedelta(microseconds=1)) == 1
    assert asha not in _dates(store)


async def test_raising_listener_does_not_stop_others(hass, caplog):
    store = await _store(hass)
    calls = []

    def boom() -> None:
        raise RuntimeError("listener broke")

    store.async_add_listener(boom)
    store.async_add_listener(lambda: calls.append(store.revision))
    result = await store.async_apply([{"op": const.OP_SET_DIET, "value": "vegan"}], WRITER)
    assert result.revision == 1
    assert calls == [1]
    assert "listener failed" in caplog.text


async def test_device_commits_notify_listeners(hass):
    store = await _store(hass)
    calls = []
    store.async_add_listener(lambda: calls.append(store.revision))
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0")
    await store.async_set_device_settings(kiosk_id, {"mic_corner": "LEFT"})
    await store.async_rename_device(kiosk_id, "Counter")
    await store.async_remove_device(kiosk_id)
    assert calls == [1, 2, 3, 4]


async def test_unload_flushes_pending_save(hass, hass_storage):
    store = await _store(hass)
    store.async_start_daily_purge()
    await store.async_apply([{"op": const.OP_SET_DIET, "value": "jain"}], WRITER)
    # No time passes: the delayed save has not run yet.
    assert const.STORAGE_KEY not in hass_storage

    await store.async_shutdown()
    assert hass_storage[const.STORAGE_KEY]["data"]["diet"]["value"] == "jain"

    reloaded = await _store(hass)
    assert reloaded.snapshot()["diet"]["value"] == "jain"
    assert reloaded.revision == 1


async def test_register_binds_device_to_first_user(hass, hass_storage, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    store = await _store(hass)
    kiosk_id = new_id()
    device = await store.async_register(kiosk_id, "kiosk", "1.0", user_id=WRITER)
    assert device.owner_user_id == WRITER
    assert store.get_device(kiosk_id) == device
    assert store.get_device(new_id()) is None

    # Another user is refused, and nothing changes.
    revision = store.revision
    with pytest.raises(KioskStoreError) as err:
        await store.async_register(kiosk_id, "kiosk", "2.0", user_id=OTHER)
    assert err.value.code == "unauthorized"
    assert store.revision == revision
    assert store.get_device(kiosk_id).app_version == "1.0"

    # The binding survives a reload.
    await _flush_save(hass, freezer)
    assert hass_storage[const.STORAGE_KEY]["data"]["devices"][0]["owner_user_id"] == WRITER
    reloaded = await _store(hass)
    assert reloaded.get_device(kiosk_id).owner_user_id == WRITER


async def test_unbound_saved_device_is_claimed_once(hass, hass_storage):
    # A device saved before bindings existed has no owner; the first user to register it claims it.
    kiosk_id = new_id()
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "minor_version": 1,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 3,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": dict(const.KIOSK_DEFAULTS),
                    "last_seen": None,
                    "app_version": "1.0",
                }
            ],
        },
    }
    store = await _store(hass)
    assert store.get_device(kiosk_id).owner_user_id is None
    device = await store.async_register(kiosk_id, "kiosk", "1.0", user_id=OTHER)
    assert device.owner_user_id == OTHER
    # Claiming is a change subscribers see.
    assert store.revision == 4
    with pytest.raises(KioskStoreError):
        await store.async_register(kiosk_id, "kiosk", "1.0", user_id=WRITER)


async def test_load_kiosk_without_presence_sensor_reads_empty(hass, hass_storage):
    kiosk_id = new_id()
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 1,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": {"night_start": "22:00"},
                    "last_seen": None,
                    "app_version": None,
                    "owner_user_id": None,
                }
            ],
        },
    }
    store = await _store(hass)
    settings = store.get_device(kiosk_id).settings
    assert settings["presence_sensor"] == ""
    assert settings["night_start"] == "22:00"


async def test_load_drops_stored_photo_interval(hass, hass_storage):
    tv_id, kiosk_id = new_id(), new_id()

    def stored(device_id, kind, settings):
        return {
            "device_id": device_id,
            "kind": kind,
            "name": "Device",
            "settings": settings,
            "last_seen": None,
            "app_version": None,
            "owner_user_id": None,
        }

    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 3,
            "devices": [
                stored(tv_id, "tv", {"photo_interval": "H1", "background_style": "AURORA"}),
                stored(kiosk_id, "kiosk", {"photo_interval": "M5"}),
            ],
        },
    }
    store = await _store(hass)
    assert dict(store.get_device(tv_id).settings) == {
        "background_style": "AURORA",
        "weather_entity": "weather.home",
        "clock_style": "GLASS",
    }
    # The kiosk drops its stored photo interval too and keeps the defaults.
    assert dict(store.get_device(kiosk_id).settings) == dict(const.KIOSK_DEFAULTS)


async def test_register_records_first_registration_time(hass, freezer):
    freezer.move_to("2026-12-17 10:00:00+00:00")
    store = await _store(hass)
    kiosk_id = new_id()
    device = await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    assert device.registered_at == "2026-12-17T10:00:00+00:00"
    assert device.details == {}
    # A later register is a heartbeat: the first registration time stays.
    freezer.move_to("2026-12-18 09:00:00+00:00")
    device = await store.async_register(kiosk_id, "kiosk", "1.1", user_id="u1")
    assert device.registered_at == "2026-12-17T10:00:00+00:00"


async def test_load_keeps_devices_saved_without_details(hass, hass_storage):
    kiosk_id = new_id()
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 2,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": {},
                    "last_seen": None,
                    "app_version": "1.0",
                    "owner_user_id": "u1",
                }
            ],
        },
    }
    store = await _store(hass)
    device = store.get_device(kiosk_id)
    assert device.details == {}
    assert device.registered_at is None


async def test_set_device_details_merges_drops_invalid_and_skips_no_change(hass):
    store = await _store(hass)
    kiosk_id = new_id()
    await store.async_register(kiosk_id, "kiosk", "1.0", user_id="u1")
    rev = store.revision

    new_rev = await store.async_set_device_details(
        kiosk_id, {"manufacturer": "Acme", "model": "Tab 10", "os": "Android 16", "os_api": 36}
    )
    assert new_rev == rev + 1
    assert dict(store.get_device(kiosk_id).details) == {
        "manufacturer": "Acme",
        "model": "Tab 10",
        "os": "Android 16",
        "os_api": 36,
    }

    # Same details again: no new revision.
    assert await store.async_set_device_details(
        kiosk_id, {"manufacturer": "Acme", "model": "Tab 10"}
    ) == rev + 1

    # A valid new value replaces its key; an invalid one is dropped and the
    # stored value of that key stays.
    await store.async_set_device_details(kiosk_id, {"os": "Android 17", "model": "", "os_api": "x"})
    assert dict(store.get_device(kiosk_id).details) == {
        "manufacturer": "Acme",
        "model": "Tab 10",
        "os": "Android 17",
        "os_api": 36,
    }

    with pytest.raises(KioskStoreError):
        await store.async_set_device_details(new_id(), {"model": "Tab"})


async def test_paired_tv_records_first_registration_time(hass, freezer):
    freezer.move_to("2026-12-17 10:00:00+00:00")
    store = await _store(hass)
    tv_id = new_id()
    device = await store.async_add_paired_device(tv_id, "Den", user_id="tv-user")
    assert device.registered_at == "2026-12-17T10:00:00+00:00"
    # Registering afterwards keeps it.
    freezer.move_to("2026-12-18 10:00:00+00:00")
    device = await store.async_register(tv_id, "tv", "1.0", user_id="tv-user")
    assert device.registered_at == "2026-12-17T10:00:00+00:00"


async def test_load_ignores_device_keys_from_a_newer_release(hass, hass_storage):
    kiosk_id = new_id()
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 2,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": {},
                    "last_seen": None,
                    "app_version": "1.0",
                    "owner_user_id": "u1",
                    "something_newer": {"x": 1},
                }
            ],
        },
    }
    store = await _store(hass)
    assert store.get_device(kiosk_id).name == "Kiosk"


def _fest(cid, art=None, kind="festival"):
    item = {"id": cid, "kind": kind, "label_en": cid.title(), "label_hi": cid, "default_on": True}
    if art is not None:
        item["art"] = art
    return item


async def test_art_never_shown_on_for_items_with_no_art(hass):
    store = await _store(hass)
    await store.async_publish_catalogue(
        [_fest("muharram", "none", kind="holiday"), _fest("diwali", "scene"), _fest("onam", "sparkle"), _fest("holi")]
    )
    assert store.art_kind("muharram") == "none"
    assert store.art_kind("holi") is None
    assert store.art_kind("missing") is None

    def art_on(item_id):
        return {"op": "set_toggle", "scope": "art", "id": item_id, "on": True}

    result = await store.async_apply([art_on("muharram"), art_on("diwali")], user_id="u1")
    # Both are accepted...
    assert result.rejected == []
    # ...but art for the no-art item is never surfaced as on: not in the
    # snapshot, not in the change log, not to the switch.
    toggles = store.snapshot()["toggles"]["art"]
    assert toggles["muharram"]["on"] is False
    assert toggles["diwali"]["on"] is True
    changes = store.changes_since(result.revision - 1, store.epoch)
    shown = {c["id"]: c["on"] for c in changes if c["type"] == "toggle"}
    assert shown == {"muharram": False, "diwali": True}
    assert store.toggle_state("art", "muharram") is False
    # An item with art that nobody set keeps its default.
    assert store.toggle_state("art", "holi") is True
    # The stored choice is kept: if the item later gets art, it is on again.
    await store.async_publish_catalogue(
        [_fest("muharram", "sparkle", kind="holiday"), _fest("diwali", "scene"), _fest("onam", "sparkle"), _fest("holi")]
    )
    assert store.snapshot()["toggles"]["art"]["muharram"]["on"] is True
    assert store.toggle_state("art", "muharram") is True
    # On Home toggles are unaffected by art kinds.
    await store.async_publish_catalogue([_fest("muharram", "none", kind="holiday")])
    await store.async_apply([{"op": "set_toggle", "scope": "holiday", "id": "muharram", "on": True}], user_id="u1")
    assert store.snapshot()["toggles"]["holiday"]["muharram"]["on"] is True
    assert store.toggle_state("art", "muharram", default=True) is False


async def test_announcements_saved_and_loaded(hass, hass_storage, freezer):
    freezer.move_to("2026-12-17 10:00:00+00:00")
    kiosk_id = new_id()
    keep, expired = new_id(), new_id()
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 1,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": {},
                    "last_seen": None,
                    "app_version": None,
                    "owner_user_id": "u1",
                }
            ],
            "announcements": [
                {
                    "id": keep,
                    "text": "Keep me",
                    "targets": "all",
                    "speak": True,
                    "created_at": "2026-12-17T09:00:00+00:00",
                    "expires_at": None,
                    "created_by": "u1",
                    "dismissed_by": [kiosk_id],
                },
                {
                    "id": expired,
                    "text": "Old",
                    "targets": "all",
                    "speak": False,
                    "created_at": "2026-12-17T08:00:00+00:00",
                    "expires_at": "2026-12-17T09:00:00+00:00",
                    "created_by": None,
                    "dismissed_by": [],
                },
                {"id": "broken"},
                "not even a dict",
            ],
        },
    }
    store = await _store(hass)
    overview = store.announcements.overview()
    assert [a["id"] for a in overview] == [keep]
    assert overview[0]["dismissed_by"] == [kiosk_id]
    saved = store._data_to_save()["announcements"]
    assert [a["id"] for a in saved] == [keep]
    # Who sent it is saved, but never shown.
    assert saved[0]["created_by"] == "u1"
    assert "created_by" not in overview[0]



async def test_damaged_saved_announcements_never_stop_loading(hass, hass_storage, freezer):
    freezer.move_to("2026-12-17 10:00:00+00:00")
    kiosk_id, gone_id = new_id(), new_id()

    def ann(**over):
        item = {
            "id": new_id(),
            "text": "Hi",
            "targets": "all",
            "speak": False,
            "created_at": "2026-12-17T09:00:00+00:00",
            "expires_at": None,
            "created_by": None,
            "dismissed_by": [],
        }
        item.update(over)
        return item

    good = ann()
    to_known = ann(targets=[kiosk_id, gone_id], dismissed_by=[gone_id, kiosk_id])
    only_gone = ann(targets=[gone_id])
    many = [ann(created_at=f"2026-12-17T09:{m:02d}:30+00:00") for m in range(25)]
    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 1,
            "devices": [
                {
                    "device_id": kiosk_id,
                    "kind": "kiosk",
                    "name": "Kiosk",
                    "settings": {},
                    "last_seen": None,
                    "app_version": None,
                    "owner_user_id": "u1",
                }
            ],
            "announcements": [
                good,
                to_known,
                only_gone,
                ann(dismissed_by=None),
                ann(dismissed_by=5),
                ann(expires_at="2026-02-30T00:00:00+00:00"),
                ann(expires_at="2026-12-20T10:00:00"),
                ann(expires_at="2026-12-20T10:00:00+99:00"),
                ann(created_at=None),
                ann(created_at="yesterday"),
                ann(text=None),
                ann(targets=[]),
                {"id": new_id()},
                None,
                *many,
            ],
        },
    }
    store = await _store(hass)
    overview = store.announcements.overview()
    ids = [a["id"] for a in overview]
    # At most 20 kept, the newest; damaged entries dropped without an error.
    assert len(ids) == 20
    assert ids == [a["id"] for a in many[-20:]]
    assert only_gone["id"] not in ids

    # Below the cap, unknown displays are dropped from targets and dismissals.
    hass_storage[const.STORAGE_KEY]["data"]["announcements"] = [good, to_known, only_gone]
    store = await _store(hass)
    overview = {a["id"]: a for a in store.announcements.overview()}
    assert set(overview) == {good["id"], to_known["id"]}
    assert overview[to_known["id"]]["targets"] == [kiosk_id]
    assert overview[to_known["id"]]["dismissed_by"] == [kiosk_id]


async def test_tv_paired_before_animations_has_no_value_and_keeps_a_choice(hass, hass_storage):
    old_tv, new_tv = new_id(), new_id()

    def stored(device_id, settings):
        return {
            "device_id": device_id, "kind": "tv", "name": "TV", "settings": settings,
            "last_seen": None, "app_version": None, "owner_user_id": None,
        }

    hass_storage[const.STORAGE_KEY] = {
        "version": const.STORAGE_VERSION,
        "key": const.STORAGE_KEY,
        "data": {
            "revision": 3,
            "devices": [
                stored(old_tv, {"background_style": "AURORA", "weather_entity": "weather.home", "clock_style": "GLASS"}),
                stored(new_tv, {"animations": True}),
            ],
        },
    }
    store = await _store(hass)
    # An upgraded TV is left alone: nothing is sent for animations until one is stored.
    assert "animations" not in store.get_device(old_tv).settings
    assert store.get_device(new_tv).settings["animations"] is True
    by_id = {d["device_id"]: d for d in store.snapshot()["devices"]}
    assert "animations" not in by_id[old_tv]["settings"]
    assert by_id[new_tv]["settings"]["animations"] is True


async def test_set_device_settings_if_unset_skips_stored_keys(hass):
    store = await _store(hass)
    tv = (await store.async_register(new_id(), "tv", "1.0")).device_id
    revision, applied = await store.async_set_device_settings_if_unset(tv, {"animations": True})
    assert applied is True and store.get_device(tv).settings["animations"] is True
    revision2, applied2 = await store.async_set_device_settings_if_unset(tv, {"animations": False})
    assert (revision2, applied2) == (revision, False)
    assert store.get_device(tv).settings["animations"] is True
    with pytest.raises(vol.Invalid):
        await store.async_set_device_settings_if_unset(tv, {"animations": 1})
