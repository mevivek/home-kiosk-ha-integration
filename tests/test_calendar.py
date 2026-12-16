"""Tests for the family-dates calendar entity. All names are invented."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.calendar import CalendarEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.kitchen_kiosk.const import DOMAIN
from custom_components.kitchen_kiosk.store import KioskStore

from .common import date_item, new_id

ENTITY_ID = "calendar.kitchen_kiosk_family_dates"
UTC = timezone.utc


@pytest.fixture
async def setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    entity = hass.data["calendar"].get_entity(ENTITY_ID)
    assert entity is not None
    return entry, store, entity


def _live(store: KioskStore):
    return [d for d in store.family_dates if not d.deleted]


def _day(year, month, day):
    return datetime(year, month, day, tzinfo=UTC)


async def test_entity_registered_on_hub_device(hass, setup):
    entry, _store, entity = setup
    registry = er.async_get(hass)
    reg = registry.async_get(ENTITY_ID)
    assert reg.unique_id == "kitchen_kiosk_family_dates"
    device = dr.async_get(hass).async_get(reg.device_id)
    assert device.name == "Kitchen Kiosk hub"
    assert entity.supported_features == (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
    )


async def test_events_are_all_day_yearly_in_range(hass, setup):
    _entry, store, entity = setup
    bday, anniv, other, leap = new_id(), new_id(), new_id(), new_id()
    await store.async_apply(
        [
            {"op": "upsert_date", "date": date_item(id=bday, name="Asha", kind="birthday", month=4, day=12)},
            {"op": "upsert_date", "date": date_item(id=anniv, name="Ravi and Asha", kind="anniversary", month=4, day=20, year=None)},
            {"op": "upsert_date", "date": date_item(id=other, name="Diwali party", kind="other", month=5, day=1, year=None)},
            {"op": "upsert_date", "date": date_item(id=leap, name="Leap", kind="birthday", month=2, day=29, year=2000)},
        ],
        "u",
    )
    events = await entity.async_get_events(hass, _day(2027, 4, 1), _day(2027, 6, 1))
    by_uid = {e.uid: e for e in events}
    assert set(by_uid) == {bday, anniv, other}
    assert by_uid[bday].start == date(2027, 4, 12)
    assert by_uid[bday].end == date(2027, 4, 13)
    assert by_uid[bday].summary == "Asha"
    assert by_uid[bday].description == "Birthday"
    assert by_uid[anniv].description == "Anniversary"
    assert not by_uid[other].description
    assert by_uid[bday].rrule == "FREQ=YEARLY"

    # Feb 29 shows on Feb 28 in a non-leap year, and on Feb 29 in a leap year.
    events = await entity.async_get_events(hass, _day(2027, 2, 1), _day(2027, 3, 31))
    assert [e.start for e in events if e.uid == leap] == [date(2027, 2, 28)]
    events = await entity.async_get_events(hass, _day(2028, 2, 1), _day(2028, 3, 31))
    assert [e.start for e in events if e.uid == leap] == [date(2028, 2, 29)]

    # Not before the birth year; tombstones never show.
    assert not [e for e in await entity.async_get_events(hass, _day(1999, 2, 1), _day(1999, 3, 31)) if e.uid == leap]
    await store.async_apply([{"op": "delete_date", "id": bday}], "u")
    events = await entity.async_get_events(hass, _day(2027, 4, 1), _day(2027, 6, 1))
    assert bday not in {e.uid for e in events}


async def test_event_property_is_next_occurrence(hass, setup, freezer):
    _entry, store, entity = setup
    assert entity.event is None
    freezer.move_to("2027-03-10 12:00:00+00:00")
    await store.async_apply(
        [
            {"op": "upsert_date", "date": date_item(id=new_id(), name="Past", month=1, day=5, year=None)},
            {"op": "upsert_date", "date": date_item(id=new_id(), name="Later", month=9, day=9, year=None)},
        ],
        "u",
    )
    # A past date rolls to next year; the earliest of several wins.
    nxt = entity.event
    assert (nxt.summary, nxt.start) == ("Later", date(2027, 9, 9))
    await store.async_apply([{"op": "delete_date", "id": [d.id for d in _live(store) if d.name == "Later"][0]}], "u")
    nxt = entity.event
    assert (nxt.summary, nxt.start) == ("Past", date(2028, 1, 5))
    # Today counts.
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=new_id(), name="Today", month=3, day=10, year=None)}], "u")
    assert (entity.event.summary, entity.event.start) == ("Today", date(2027, 3, 10))
    # Tomorrow is later than today.
    freezer.move_to("2027-03-11 12:00:00+00:00")
    assert entity.event.start == date(2028, 1, 5)


async def test_event_property_feb_29_fallback(hass, setup, freezer):
    _entry, store, entity = setup
    await store.async_apply([{"op": "upsert_date", "date": date_item(name="Leap", month=2, day=29, year=2000)}], "u")
    freezer.move_to("2027-02-20 12:00:00+00:00")
    assert entity.event.start == date(2027, 2, 28)
    freezer.move_to("2027-03-01 12:00:00+00:00")
    assert entity.event.start == date(2028, 2, 29)


async def test_calendar_create_requires_all_day(hass, setup):
    _entry, store, entity = setup
    start = datetime(2027, 4, 12, 9, 0, tzinfo=UTC)
    with pytest.raises(HomeAssistantError) as err:
        await entity.async_create_event(
            dtstart=start, dtend=start + timedelta(hours=1), summary="Asha"
        )
    assert "all-day" in str(err.value)
    assert "Asha" not in str(err.value)
    assert not _live(store)

    # No rrule and FREQ=YEARLY are accepted.
    await entity.async_create_event(dtstart=date(2027, 4, 12), dtend=date(2027, 4, 13), summary="Asha")
    await entity.async_create_event(
        dtstart=date(2027, 5, 1), dtend=date(2027, 5, 2), summary="Ravi", rrule="FREQ=YEARLY"
    )
    assert len(_live(store)) == 2

    for rule in ("FREQ=WEEKLY", "FREQ=YEARLY;COUNT=3", "FREQ=DAILY"):
        with pytest.raises(HomeAssistantError) as err:
            await entity.async_create_event(
                dtstart=date(2027, 6, 1), dtend=date(2027, 6, 2), summary="Nope", rrule=rule
            )
        assert "yearly" in str(err.value).lower()
        assert rule not in str(err.value)
    assert len(_live(store)) == 2


async def test_kind_from_description_word(hass, setup):
    _entry, store, entity = setup
    cases = {
        "Birthday": "birthday",
        "birthday of the youngest": "birthday",
        "ANNIVERSARY": "anniversary",
        "Anniversary dinner": "anniversary",
        "जन्मदिन": "birthday",
        "सालगिरह मुबारक": "anniversary",
        "": "other",
        "Remember the gift": "other",
        "A birthday party": "other",
    }
    for i, (desc, kind) in enumerate(cases.items()):
        await entity.async_create_event(
            dtstart=date(2027, 3, 1 + i), dtend=date(2027, 3, 2 + i), summary=f"N{i}", description=desc
        )
    got = {d.name: d.kind for d in _live(store)}
    assert got == {f"N{i}": kind for i, kind in enumerate(cases.values())}
    assert all(d.year is None for d in _live(store))


async def test_calendar_update_applies_to_whole_series(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name="Asha", kind="birthday", month=4, day=12, year=1990)}], "u")
    await entity.async_update_event(
        did,
        {"dtstart": date(2027, 4, 14), "dtend": date(2027, 4, 15), "summary": "Asha K", "description": "Anniversary"},
        recurrence_id="2027-04-12",
        recurrence_range="THISANDFUTURE",
    )
    dates = _live(store)
    assert len(dates) == 1  # never split into a second date
    d = dates[0]
    assert (d.id, d.name, d.kind, d.month, d.day, d.year) == (did, "Asha K", "anniversary", 4, 14, 1990)

    # Same with no recurrence fields and with a bad one: all ignored.
    await entity.async_update_event(
        did,
        {"dtstart": date(2027, 4, 15), "dtend": date(2027, 4, 16), "summary": "Asha K", "description": "Birthday"},
        recurrence_id="junk",
        recurrence_range="THISEVENT",
    )
    assert len(_live(store)) == 1 and _live(store)[0].day == 15

    with pytest.raises(HomeAssistantError) as err:
        await entity.async_update_event(
            did, {"dtstart": date(2027, 4, 15), "dtend": date(2027, 4, 16), "summary": "x", "rrule": "FREQ=MONTHLY"}
        )
    assert "FREQ" not in str(err.value)
    with pytest.raises(HomeAssistantError):
        await entity.async_update_event(
            new_id(), {"dtstart": date(2027, 4, 15), "dtend": date(2027, 4, 16), "summary": "x"}
        )


async def test_calendar_delete_makes_tombstone(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=did)}], "u")
    await entity.async_delete_event(did, recurrence_id="2027-04-12", recurrence_range="THISANDFUTURE")
    assert not _live(store)
    assert [d.deleted for d in store.family_dates] == [True]
    with pytest.raises(HomeAssistantError):
        await entity.async_delete_event(did)
    with pytest.raises(HomeAssistantError):
        await entity.async_delete_event(new_id())


async def test_ui_edits_do_not_read_entity_context(hass, setup):
    """The decision is fixed: no writer check on the entity, so a stale context changes nothing."""
    from homeassistant.core import Context

    _entry, store, entity = setup
    entity.async_set_context(Context(user_id="someone-else"))
    await entity.async_create_event(dtstart=date(2027, 4, 12), dtend=date(2027, 4, 13), summary="Asha")
    assert len(_live(store)) == 1
    assert store.rejection_counts == {}


async def test_update_feb_29_shown_on_feb_28_stays_feb_29(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name="Leap", kind="birthday", month=2, day=29, year=2000)}], "u")
    # The UI shows it on 28 Feb 2027; only the summary is edited.
    await entity.async_update_event(
        did, {"dtstart": date(2027, 2, 28), "dtend": date(2027, 3, 1), "summary": "Leap K", "description": "Birthday"}
    )
    (d,) = _live(store)
    assert (d.name, d.month, d.day, d.year) == ("Leap K", 2, 29, 2000)
    # Really moving it to 28 Feb is still possible from a leap-year display (29 Feb) to another day.
    await entity.async_update_event(
        did, {"dtstart": date(2028, 3, 1), "dtend": date(2028, 3, 2), "summary": "Leap K", "description": "Birthday"}
    )
    (d,) = _live(store)
    assert (d.month, d.day, d.year) == (3, 1, 2000)


async def test_update_from_later_year_keeps_birth_year_and_unchanged_day(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=did, name="Asha", kind="birthday", month=4, day=12, year=1990)}], "u")
    # Edit the 2031 occurrence's summary only.
    await entity.async_update_event(
        did, {"dtstart": date(2031, 4, 12), "dtend": date(2031, 4, 13), "summary": "Asha K", "description": "Birthday"},
        recurrence_id="2031-04-12",
    )
    (d,) = _live(store)
    assert (d.name, d.month, d.day, d.year) == ("Asha K", 4, 12, 1990)
    # Move the date from the 2031 occurrence: month/day change, the birth year does not.
    await entity.async_update_event(
        did, {"dtstart": date(2031, 5, 2), "dtend": date(2031, 5, 3), "summary": "Asha K", "description": "Birthday"}
    )
    (d,) = _live(store)
    assert (d.month, d.day, d.year) == (5, 2, 1990)


async def test_update_without_description_keeps_kind(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply([{"op": "upsert_date", "date": date_item(id=did, kind="anniversary", month=4, day=12)}], "u")
    await entity.async_update_event(did, {"dtstart": date(2027, 4, 12), "dtend": date(2027, 4, 13), "summary": "Renamed"})
    (d,) = _live(store)
    assert (d.name, d.kind) == ("Renamed", "anniversary")
    # An explicit description still sets the kind.
    await entity.async_update_event(
        did, {"dtstart": date(2027, 4, 12), "dtend": date(2027, 4, 13), "summary": "Renamed", "description": "Birthday"}
    )
    assert _live(store)[0].kind == "birthday"


async def test_move_feb_29_to_feb_28_in_leap_year_view(hass, setup):
    _entry, store, entity = setup
    did = new_id()
    await store.async_apply(
        [{"op": "upsert_date", "date": date_item(id=did, name="Leap", kind="birthday", month=2, day=29, year=2000)}],
        "u",
    )
    # In a leap year (2028) the UI shows 29 Feb, so moving to 28 Feb really changes the day.
    await entity.async_update_event(
        did, {"dtstart": date(2028, 2, 28), "dtend": date(2028, 3, 1), "summary": "Leap", "description": "Birthday"}
    )
    (d,) = _live(store)
    assert (d.month, d.day, d.year) == (2, 28, 2000)


async def test_future_birth_year_is_skipped_before_year_and_next_occurrence_waits(hass, setup, freezer):
    _entry, store, entity = setup
    did = new_id()
    freezer.move_to("2027-06-01 12:00:00+00:00")
    await store.async_apply(
        [{"op": "upsert_date", "date": date_item(id=did, name="Future", kind="birthday", month=3, day=15, year=2030)}],
        "u",
    )
    assert await entity.async_get_events(hass, _day(2027, 1, 1), _day(2030, 1, 1)) == []
    events = await entity.async_get_events(hass, _day(2030, 1, 1), _day(2031, 1, 1))
    assert [e.start for e in events] == [date(2030, 3, 15)]
    assert entity.event is not None and entity.event.start == date(2030, 3, 15)
