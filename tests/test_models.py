"""Tests for the pure data model and its validation."""

from __future__ import annotations

import pytest
import voluptuous as vol

from custom_components.home_kiosk import const, models

from .common import date_item


def test_date_validation_limits():
    # Rejected: name too long, control character, impossible days, out-of-range year.
    for bad in (
        date_item(name="A" * 61),
        date_item(name="As\x07ha"),
        date_item(name=""),
        date_item(name="   "),
        date_item(month=4, day=31),
        date_item(month=2, day=30),
        date_item(month=13, day=1),
        date_item(month=0, day=1),
        date_item(day=0),
        date_item(year=1899),
        date_item(year=2101),
        date_item(kind="wedding"),
        date_item(id="not-a-uuid"),
        date_item(id="3f1c2a7e-8b4d-1c1e-9f2a-1b2c3d4e5f60"),  # uuid1, not uuid4
        date_item(month=True),
        date_item(day="12"),
        date_item(extra="x"),
    ):
        with pytest.raises(vol.Invalid) as err:
            models.validate_family_date(bad)
        # The reason is short and never echoes the name.
        assert "Asha" not in str(err.value)
        assert len(str(err.value)) <= 40

    # Accepted: 29 Feb, a null year, kind "other", a 60-char name, the year bounds.
    leap = models.validate_family_date(date_item(month=2, day=29, year=None))
    assert (leap.month, leap.day, leap.year) == (2, 29, None)
    assert models.validate_family_date(date_item(kind="other")).kind == "other"
    assert models.validate_family_date(date_item(kind="anniversary")).kind == "anniversary"
    assert models.validate_family_date(date_item(name="R" * 60)).name == "R" * 60
    assert models.validate_family_date(date_item(year=1900)).year == 1900
    assert models.validate_family_date(date_item(year=2100)).year == 2100
    no_year = date_item()
    del no_year["year"]
    assert models.validate_family_date(no_year).year is None

    parsed = models.validate_family_date(date_item(name="Ravi"))
    assert isinstance(parsed, models.FamilyDate)
    assert parsed.name == "Ravi"
    assert parsed.deleted is False


def test_settings_defaults_and_rejects():
    assert models.default_settings("kiosk") == {
        "night_start": "23:00",
        "night_end": "06:00",
        "mic_corner": "RIGHT",
        "voice_enabled": False,
        "clock_style": "GLASS",
        "presence_sensor": "",
    }
    assert models.default_settings("tv") == {
        "background_style": "ATMOSPHERIC",
        "weather_entity": "weather.home",
        "clock_style": "GLASS",
    }

    for bad in (
        {"night_start": "24:00"},
        {"night_end": "6:00"},
        {"night_start": "23:60"},
        {"night_start": "２３:00"},  # full-width digits are not [0-9]
        {"mic_corner": "UP"},
        {"mic_corner": "TOP"},
        {"voice_enabled": "yes"},
        {"voice_enabled": 1},
        {"brightness": 5},
    ):
        with pytest.raises(vol.Invalid):
            models.validate_settings("kiosk", bad)

    # A TV has only a background style and a weather entity.
    with pytest.raises(vol.Invalid):
        models.validate_settings("tv", {"mic_corner": "LEFT"})
    with pytest.raises(vol.Invalid):
        models.validate_settings("toaster", {"photo_interval": "H1"})

    assert models.validate_settings(
        "kiosk", {"night_start": "22:30", "mic_corner": "LEFT", "voice_enabled": True}
    ) == {"night_start": "22:30", "mic_corner": "LEFT", "voice_enabled": True}
    assert models.validate_settings("tv", {"background_style": "AURORA"}) == {
        "background_style": "AURORA"
    }


def test_tv_settings_defaults():
    assert const.BACKGROUND_STYLES == ("ATMOSPHERIC", "AURORA", "MINIMAL")
    assert dict(const.TV_DEFAULTS) == {
        "background_style": "ATMOSPHERIC",
        "weather_entity": "weather.home",
        "clock_style": "GLASS",
    }
    assert models.default_settings("tv") == dict(const.TV_DEFAULTS)
    for style in const.BACKGROUND_STYLES:
        assert models.validate_settings("tv", {"background_style": style}) == {
            "background_style": style
        }
    for bad in ("aurora", "NIGHT", "", None, 1):
        with pytest.raises(vol.Invalid):
            models.validate_settings("tv", {"background_style": bad})


@pytest.mark.parametrize("kind", ["kiosk", "tv"])
def test_clock_style_validation_and_default(kind):
    assert const.CLOCK_STYLES == ("GLASS", "LUMINOUS")
    assert models.default_settings(kind)["clock_style"] == "GLASS"
    for style in const.CLOCK_STYLES:
        assert models.validate_settings(kind, {"clock_style": style}) == {
            "clock_style": style
        }
    for bad in ("glass", "Luminous", "NEON", "", None, 1, True):
        with pytest.raises(vol.Invalid):
            models.validate_settings(kind, {"clock_style": bad})
    # Devices stored before clock_style existed gain the default on load,
    # and a stored choice is kept.
    assert models.normalize_settings(kind, {})["clock_style"] == "GLASS"
    assert models.normalize_settings(kind, {"clock_style": "LUMINOUS"})["clock_style"] == "LUMINOUS"


def test_presence_sensor_validation_and_default():
    assert const.SETTING_PRESENCE_SENSOR == "presence_sensor"
    assert models.default_settings("kiosk")["presence_sensor"] == ""
    assert "presence_sensor" not in models.default_settings("tv")
    for good in ("", "binary_sensor.hall_motion", "binary_sensor.a1_2"):
        assert models.validate_settings("kiosk", {"presence_sensor": good}) == {
            "presence_sensor": good
        }
    for bad in (
        "sensor.x",
        "binary_sensor.Hall",
        "binary_sensor.",
        "binary_sensor.h\u0661ll",  # non-ASCII digit
        "binary_sensor.hall motion",
        "binary_sensor.hall\n",
        " binary_sensor.hall",
        None,
        1,
        True,
        ["binary_sensor.hall"],
    ):
        with pytest.raises(vol.Invalid) as err:
            models.validate_settings("kiosk", {"presence_sensor": bad})
        assert "invalid_presence_sensor" in str(err.value)
    # The TV refuses the kiosk-only key.
    with pytest.raises(vol.Invalid):
        models.validate_settings("tv", {"presence_sensor": ""})
    with pytest.raises(vol.Invalid):
        models.validate_settings("tv", {"presence_sensor": "binary_sensor.hall_motion"})
    # Devices stored before the setting existed read "", and a stored choice is kept.
    assert models.normalize_settings("kiosk", {"clock_style": "LUMINOUS"})["presence_sensor"] == ""
    assert (
        models.normalize_settings("kiosk", {"presence_sensor": "binary_sensor.hall_motion"})[
            "presence_sensor"
        ]
        == "binary_sensor.hall_motion"
    )
    assert "presence_sensor" not in models.normalize_settings("tv", {"presence_sensor": "binary_sensor.x"})


def test_kiosk_ignores_legacy_photo_interval():
    assert models.validate_settings(
        "kiosk", {"photo_interval": "H1", "mic_corner": "LEFT"}
    ) == {"mic_corner": "LEFT"}
    assert models.validate_settings("kiosk", {"photo_interval": "X"}) == {}
    assert "photo_interval" not in models.default_settings("kiosk")


def test_tv_rejects_photo_interval():
    with pytest.raises(vol.Invalid):
        models.validate_settings("tv", {"photo_interval": "H1"})


def test_tv_weather_entity_validation():
    for good in ("", "weather.home", "weather.home_2", "weather." + "a" * 64):
        assert models.validate_settings("tv", {"weather_entity": good}) == {
            "weather_entity": good
        }
    for bad in (
        "light.x",
        "weather.Home",
        "weather.",
        "weather.home\n",
        "weather.a" + "a" * 64,
        "weather.hom\u00e9",
        " weather.home",
        None,
        5,
    ):
        with pytest.raises(vol.Invalid):
            models.validate_settings("tv", {"weather_entity": bad})


def test_normalize_settings_drops_unknown_and_fills_defaults():
    assert models.normalize_settings(
        "tv", {"photo_interval": "H1", "background_style": "MINIMAL"}
    ) == {"background_style": "MINIMAL", "weather_entity": "weather.home", "clock_style": "GLASS"}
    assert models.normalize_settings("tv", {}) == dict(const.TV_DEFAULTS)
    kiosk = models.normalize_settings("kiosk", {"mic_corner": "LEFT", "bogus": 1})
    assert kiosk == {**const.KIOSK_DEFAULTS, "mic_corner": "LEFT"}


def test_diet_options():
    assert const.DIET_OPTIONS == (
        "not_set",
        "vegetarian",
        "jain",
        "eggetarian",
        "non_vegetarian",
        "vegan",
    )
    assert const.DEFAULT_DIET == "not_set"


def test_name_rejects_format_and_separator_characters_but_keeps_joiners():
    for bad in ("As‮ha", "As ha", "As ha", "As\x00ha", "As﻿ha", "As​ha"):
        with pytest.raises(vol.Invalid) as err:
            models.validate_family_date(date_item(name=bad))
        assert str(err.value) == "invalid_name"
    # Devanagari needs ZWJ (U+200D) and ZWNJ (U+200C).
    with_zwj = "अनु‍ज"
    assert models.validate_family_date(date_item(name=with_zwj)).name == with_zwj
    with_zwnj = "क‌ष"
    assert models.validate_family_date(date_item(name=with_zwnj)).name == with_zwnj
    # The same rule covers device names.
    with pytest.raises(vol.Invalid):
        models.validate_device_name("Kitchen‮")
    assert models.validate_device_name("रसोई‍") == "रसोई‍"


def test_upsert_with_deleted_true_is_refused():
    with pytest.raises(vol.Invalid) as err:
        models.validate_family_date(date_item(deleted=True))
    assert str(err.value) == "invalid_deleted"
    assert models.validate_family_date(date_item(deleted=False)).deleted is False


def test_unknown_field_reason():
    with pytest.raises(vol.Invalid) as err:
        models.validate_family_date(date_item(colour="red"))
    assert str(err.value) == "unknown_field"


def test_clean_device_details_keeps_valid_and_drops_the_rest():
    assert models.clean_device_details(
        {"manufacturer": "  Acme ", "model": "Tab 10", "os": "Android 16", "os_api": 36}
    ) == {"manufacturer": "Acme", "model": "Tab 10", "os": "Android 16", "os_api": 36}
    # Bad values and unknown keys are dropped one by one, never refused.
    assert models.clean_device_details(
        {
            "manufacturer": "",
            "model": "M" * 41,
            "os": "Android\n16",
            "os_api": True,
            "serial": "ABC123",
            "ip": "192.0.2.1",
        }
    ) == {}
    assert models.clean_device_details({"model": "M" * 40})["model"] == "M" * 40
    assert models.clean_device_details({"os": "   "}) == {}
    assert models.clean_device_details({"os": "Android‮16"}) == {}
    for bad_api in (0, 1001, "36", 36.0, None, -1):
        assert models.clean_device_details({"os_api": bad_api}) == {}
    assert models.clean_device_details({"os_api": 1}) == {"os_api": 1}
    assert models.clean_device_details({"os_api": 1000}) == {"os_api": 1000}
    for not_a_mapping in (None, [], "Acme", 5):
        assert models.clean_device_details(not_a_mapping) == {}


def test_device_details_and_registered_at_in_as_dict():
    device = models.Device(
        device_id="d",
        kind="kiosk",
        name="Kiosk",
        settings={},
        last_seen=None,
        app_version=None,
    )
    out = device.as_dict()
    assert out["details"] == {}
    assert out["registered_at"] is None
    # Stored details are cleaned again when a device is built.
    device = models.Device(
        device_id="d",
        kind="tv",
        name="TV",
        settings={},
        last_seen=None,
        app_version=None,
        details={"model": "Box", "serial": "X"},
        registered_at="2026-12-17T10:00:00+00:00",
    )
    assert device.as_dict()["details"] == {"model": "Box"}
    assert device.as_dict()["registered_at"] == "2026-12-17T10:00:00+00:00"
    with pytest.raises(TypeError):
        device.details["model"] = "Other"  # type: ignore[index]


def test_catalogue_item_art_kind_optional_and_unknown_dropped():
    base = {"id": "muharram", "kind": "holiday", "label_en": "Muharram", "label_hi": "मुहर्रम", "default_on": True}
    assert "art" not in models.validate_catalogue_item(dict(base))
    for kind in ("scene", "sparkle", "none"):
        assert models.validate_catalogue_item({**base, "art": kind})["art"] == kind
    # An art kind this server does not know is dropped, never refused.
    for unknown in ("glitter", "", None, 3, ["none"]):
        assert "art" not in models.validate_catalogue_item({**base, "art": unknown})
    # Other unknown keys are still refused.
    with pytest.raises(vol.Invalid):
        models.validate_catalogue_item({**base, "colour": "red"})


def test_announcement_text_cleaning():
    assert models.clean_announcement_text("  Dinner is ready  ") == "Dinner is ready"
    # Line breaks and tabs become spaces; other control and format characters go.
    assert models.clean_announcement_text("Dinner\nis\tready") == "Dinner is ready"
    assert models.clean_announcement_text("Din\x00ner‮!") == "Dinner!"
    # ZWJ/ZWNJ stay (Devanagari spelling needs them).
    assert models.clean_announcement_text("क्‍ष") == "क्‍ष"
    assert models.clean_announcement_text("a" * 200) == "a" * 200
    for bad in ("", "   ", "\x00\n", "a" * 201, None, 5, ["hi"]):
        with pytest.raises(vol.Invalid):
            models.clean_announcement_text(bad)


def test_announcement_targets_and_duration():
    ids = ["0f8fad5b-d9cb-469f-a165-70867728950e", "7c9e6679-7425-40de-944b-e07fc1f90ae7"]
    assert models.validate_announce_targets("all") == "all"
    assert models.validate_announce_targets(ids) == ids
    for bad in ([], [ids[0], ids[0]], ["not-a-uuid"], "ALL", None, ids[0], [ids[0]] * 21):
        with pytest.raises(vol.Invalid):
            models.validate_announce_targets(bad)
    assert models.validate_announce_duration(None) is None
    assert models.validate_announce_duration(1) == 1
    assert models.validate_announce_duration(30 * 86400) == 30 * 86400
    for bad in (0, -5, 30 * 86400 + 1, True, 1.5, "60"):
        with pytest.raises(vol.Invalid):
            models.validate_announce_duration(bad)


def test_tv_animations_setting_has_no_default_and_is_boolean_only():
    assert const.SETTING_ANIMATIONS == "animations"
    # No default: absent until a value is stored, TV only (the TV tells "never set" from "off").
    assert "animations" not in models.default_settings("tv")
    assert "animations" not in models.default_settings("kiosk")
    assert "animations" in const.TV_SELF_SETTINGS
    # Booleans only: never 0/1, strings or null.
    for good in (True, False):
        assert models.validate_settings("tv", {"animations": good}) == {"animations": good}
    for bad in (0, 1, "true", "false", "", None, [], {}):
        with pytest.raises(vol.Invalid) as err:
            models.validate_settings("tv", {"animations": bad})
        assert "invalid_animations" in str(err.value)
    # Not a kiosk setting.
    with pytest.raises(vol.Invalid):
        models.validate_settings("kiosk", {"animations": True})
    # A TV stored before the setting existed stays without it (no value is made up); a stored
    # choice, either way, is kept.
    old = {"background_style": "AURORA", "weather_entity": "weather.home", "clock_style": "GLASS"}
    assert "animations" not in models.normalize_settings("tv", old)
    assert models.normalize_settings("tv", {**old, "animations": True})["animations"] is True
    assert models.normalize_settings("tv", {"animations": False})["animations"] is False
    assert "animations" not in models.normalize_settings("kiosk", {"animations": True})
