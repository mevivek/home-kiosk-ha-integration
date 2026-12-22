"""Data model and validation for Home Kiosk. Pure: no Home Assistant state.

Validation errors are `vol.Invalid` with a short code as the message. A message
never echoes the rejected value, so it is safe to return to a client or log.
"""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import asdict, dataclass
import re
from types import MappingProxyType
from typing import Any, Literal
import unicodedata
import uuid

import voluptuous as vol

from .const import (
    ANNOUNCE_DURATION_MAX_S,
    ANNOUNCE_TARGETS_ALL,
    ANNOUNCE_TEXT_MAX,
    APP_VERSION_MAX,
    ART_KINDS,
    BACKGROUND_STYLES,
    CATALOGUE_ID_PATTERN,
    CATALOGUE_KINDS,
    CLOCK_STYLES,
    PRESENCE_SENSOR_PATTERN,
    DATE_KINDS,
    DEVICE_KIND_KIOSK,
    DEVICE_KIND_TV,
    DEVICE_DETAIL_OS_API_MAX,
    DEVICE_DETAIL_OS_API_MIN,
    DEVICE_DETAIL_TEXT_KEYS,
    DEVICE_DETAIL_TEXT_MAX,
    DEVICE_KINDS,
    DEVICE_NAME_MAX,
    KIOSK_DEFAULTS,
    LABEL_MAX,
    MAX_DEVICES,
    LEGACY_KIOSK_SETTINGS,
    MIC_CORNERS,
    NAME_MAX,
    SETTING_ANIMATIONS,
    SETTING_BACKGROUND_STYLE,
    SETTING_CLOCK_STYLE,
    SETTING_PRESENCE_SENSOR,
    SETTING_MIC_CORNER,
    SETTING_NIGHT_END,
    SETTING_NIGHT_START,
    SETTING_VOICE_ENABLED,
    SETTING_WEATHER_ENTITY,
    TIME_PATTERN,
    TV_DEFAULTS,
    WEATHER_ENTITY_PATTERN,
    YEAR_MAX,
    YEAR_MIN,
)

_CATALOGUE_ID_RE = re.compile(CATALOGUE_ID_PATTERN, re.ASCII)
_TIME_RE = re.compile(TIME_PATTERN, re.ASCII)
_WEATHER_ENTITY_RE = re.compile(WEATHER_ENTITY_PATTERN, re.ASCII)
_PRESENCE_SENSOR_RE = re.compile(PRESENCE_SENSOR_PATTERN, re.ASCII)

# A leap year, so 29 Feb counts as a valid day for a date with no year.
_LEAP_YEAR = 2000


@dataclass(frozen=True, slots=True)
class FamilyDate:
    """A birthday, anniversary or other yearly date. Matches the kiosk's Room row."""

    id: str
    name: str
    kind: str
    month: int
    day: int
    year: int | None
    updated_at: str
    deleted: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Plain dict for storage and the API."""
        return asdict(self)


@dataclass(frozen=True, slots=True)
class Device:
    """A kiosk or TV, with its own settings."""

    device_id: str
    kind: Literal["kiosk", "tv"]
    name: str
    settings: Mapping[str, Any]
    last_seen: str | None
    app_version: str | None
    # The Home Assistant user that first registered this device id. Only that
    # user (or an admin, for settings) may act for the device. None for a
    # device saved before bindings existed: the next register claims it.
    owner_user_id: str | None = None
    # What the display reports about itself (manufacturer, model, os, os_api).
    # Empty for apps that do not send it.
    details: Mapping[str, Any] = MappingProxyType({})
    # When this device id was first registered; None for devices saved before
    # this was recorded.
    registered_at: str | None = None

    def __post_init__(self) -> None:
        # Read-only, so a Device handed out can never change the store behind its back.
        object.__setattr__(self, "settings", MappingProxyType(dict(self.settings)))
        object.__setattr__(
            self, "details", MappingProxyType(clean_device_details(self.details or {}))
        )

    def as_dict(self) -> dict[str, Any]:
        """Plain dict for storage and the API (settings copied)."""
        return {
            "device_id": self.device_id,
            "kind": self.kind,
            "name": self.name,
            "settings": dict(self.settings),
            "last_seen": self.last_seen,
            "app_version": self.app_version,
            "owner_user_id": self.owner_user_id,
            "details": dict(self.details),
            "registered_at": self.registered_at,
        }


def _int(code: str):
    """An int that is not a bool."""

    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise vol.Invalid(code)
        return value

    return check


def _bool(code: str):
    """A real bool, never 0/1 or a string."""

    def check(value: Any) -> bool:
        if not isinstance(value, bool):
            raise vol.Invalid(code)
        return value

    return check


def _one_of(options: tuple[str, ...], code: str):
    def check(value: Any) -> str:
        if not isinstance(value, str) or value not in options:
            raise vol.Invalid(code)
        return value

    return check


# Control (Cc), format (Cf, e.g. U+202E bidi override) and line/paragraph
# separators (Zl, Zp) are refused. ZWNJ and ZWJ are format characters that
# Devanagari spelling needs, so they stay allowed.
_BANNED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})
_ALLOWED_FORMAT_CHARS = frozenset({"\u200c", "\u200d"})


def _bad_char(ch: str) -> bool:
    return ch not in _ALLOWED_FORMAT_CHARS and unicodedata.category(ch) in _BANNED_CATEGORIES


def _text(max_len: int, code: str):
    """1..max_len characters, not blank, no control, format or separator characters."""

    def check(value: Any) -> str:
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= max_len
            or not value.strip()
            or any(_bad_char(ch) for ch in value)
        ):
            raise vol.Invalid(code)
        return value

    return check


def validate_uuid4(value: Any, code: str = "invalid_id") -> str:
    """A canonical lowercase uuid4 string."""
    if not isinstance(value, str):
        raise vol.Invalid(code)
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise vol.Invalid(code) from None
    if parsed.version != 4 or str(parsed) != value:
        raise vol.Invalid(code)
    return value


def validate_catalogue_id(value: Any, code: str = "invalid_id") -> str:
    """A catalogue id: ^[a-z0-9_]{1,48}$ (ASCII)."""
    if not isinstance(value, str) or not _CATALOGUE_ID_RE.fullmatch(value):
        raise vol.Invalid(code)
    return value


def _year(value: Any) -> int | None:
    if value is None:
        return None
    _int("invalid_year")(value)
    if not YEAR_MIN <= value <= YEAR_MAX:
        raise vol.Invalid("invalid_year")
    return value


def _no_deleted_flag(value: Any) -> bool:
    # A date is deleted with `delete_date`, never by an upsert carrying deleted=true.
    if value is not False:
        raise vol.Invalid("invalid_deleted")
    return value


_FAMILY_DATE_SCHEMA = vol.Schema(
    {
        vol.Required("id"): validate_uuid4,
        vol.Required("name"): _text(NAME_MAX, "invalid_name"),
        vol.Required("kind"): _one_of(DATE_KINDS, "invalid_kind"),
        vol.Required("month"): _int("invalid_month"),
        vol.Required("day"): _int("invalid_day"),
        vol.Optional("year", default=None): _year,
        # A client's time is accepted for compatibility and ignored: Home
        # Assistant stamps every change with its own clock.
        vol.Optional("updated_at"): object,
        vol.Optional("deleted"): _no_deleted_flag,
    }
)


def _short_reason(err: vol.Invalid) -> str:
    """The first error's code; voluptuous adds paths and values we do not want."""
    if isinstance(err, vol.MultipleInvalid):
        err = err.errors[0]
    if err.error_message.startswith("required key not provided"):
        return "missing_field"
    return err.error_message


def run_schema(schema: vol.Schema, data: Any) -> Any:
    """Run a dict schema, re-raising any error as one short code.

    Unknown keys are checked first: voluptuous words that error differently
    across versions ("extra keys not allowed", "not a valid option").
    """
    if isinstance(data, dict) and isinstance(schema.schema, dict):
        known = {getattr(key, "schema", key) for key in schema.schema}
        if set(data) - known:
            raise vol.Invalid("unknown_field")
    try:
        return schema(data)
    except vol.Invalid as err:
        raise vol.Invalid(_short_reason(err)) from None


def validate_family_date(data: dict) -> FamilyDate:
    """Validate a family date from a client. `updated_at` is left empty for the store to stamp."""
    if not isinstance(data, dict):
        raise vol.Invalid("invalid_date")
    clean = run_schema(_FAMILY_DATE_SCHEMA, data)
    month, day = clean["month"], clean["day"]
    if not 1 <= month <= 12:
        raise vol.Invalid("invalid_month")
    if not 1 <= day <= calendar.monthrange(_LEAP_YEAR, month)[1]:
        raise vol.Invalid("invalid_day")
    return FamilyDate(
        id=clean["id"],
        name=clean["name"],
        kind=clean["kind"],
        month=month,
        day=day,
        year=clean["year"],
        updated_at="",
    )


def validate_device_name(value: Any) -> str:
    """A device name: 1-40 characters, no control characters."""
    return _text(DEVICE_NAME_MAX, "invalid_name")(value)


def clean_device_details(data: Mapping[str, Any]) -> dict[str, Any]:
    """The valid device details in `data`; anything else is dropped, never refused.

    Text fields are trimmed, 1-40 characters, with no control, format or
    separator characters. `os_api` is an int (not a bool) from 1 to 1000.
    Unknown keys are dropped.
    """
    if not isinstance(data, Mapping):
        return {}
    clean: dict[str, Any] = {}
    for key in DEVICE_DETAIL_TEXT_KEYS:
        value = data.get(key)
        if not isinstance(value, str):
            continue
        value = value.strip()
        if 1 <= len(value) <= DEVICE_DETAIL_TEXT_MAX and not any(_bad_char(ch) for ch in value):
            clean[key] = value
    os_api = data.get("os_api")
    if (
        isinstance(os_api, int)
        and not isinstance(os_api, bool)
        and DEVICE_DETAIL_OS_API_MIN <= os_api <= DEVICE_DETAIL_OS_API_MAX
    ):
        clean["os_api"] = os_api
    return clean


_LINE_BREAKS = frozenset("\n\r\t\u2028\u2029\x0b\x0c")


def clean_announcement_text(value: Any) -> str:
    """Announcement text: plain text, 1-200 characters once cleaned.

    Line breaks and tabs become spaces; other control, format and separator
    characters are removed (ZWNJ and ZWJ stay, as for names). Raises
    vol.Invalid("invalid_text") when nothing printable is left or it is too long.
    """
    if not isinstance(value, str) or len(value) > ANNOUNCE_TEXT_MAX * 4:
        raise vol.Invalid("invalid_text")
    text = "".join(
        " " if ch in _LINE_BREAKS else ch for ch in value if ch in _LINE_BREAKS or not _bad_char(ch)
    ).strip()
    if not 1 <= len(text) <= ANNOUNCE_TEXT_MAX:
        raise vol.Invalid("invalid_text")
    return text


def validate_announce_targets(value: Any) -> str | list[str]:
    """`"all"`, or a list of 1 to 20 distinct device ids (uuid4)."""
    if value == ANNOUNCE_TARGETS_ALL:
        return ANNOUNCE_TARGETS_ALL
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_DEVICES:
        raise vol.Invalid("invalid_targets")
    ids = [validate_uuid4(item, "invalid_targets") for item in value]
    if len(set(ids)) != len(ids):
        raise vol.Invalid("invalid_targets")
    return ids


def validate_announce_duration(value: Any) -> int | None:
    """Seconds an announcement lasts (1 s to 30 days), or None until cancelled."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= ANNOUNCE_DURATION_MAX_S:
        raise vol.Invalid("invalid_duration")
    return value


def validate_device_kind(value: Any) -> str:
    """kiosk or tv."""
    return _one_of(DEVICE_KINDS, "invalid_kind")(value)


def validate_app_version(value: Any) -> str | None:
    """An app version string, or None."""
    if value is None:
        return None
    return _text(APP_VERSION_MAX, "invalid_app_version")(value)


def _hhmm(value: Any) -> str:
    if not isinstance(value, str) or not _TIME_RE.fullmatch(value):
        raise vol.Invalid("invalid_time")
    return value


def _weather_entity(value: Any) -> str:
    """Empty (no weather), or a weather entity id."""
    if not isinstance(value, str) or (value and not _WEATHER_ENTITY_RE.fullmatch(value)):
        raise vol.Invalid("invalid_weather_entity")
    return value


def _presence_sensor(value: Any) -> str:
    """Empty (no sensor), or a binary_sensor entity id."""
    if not isinstance(value, str) or (value and not _PRESENCE_SENSOR_RE.fullmatch(value)):
        raise vol.Invalid("invalid_presence_sensor")
    return value


_SETTINGS_SCHEMAS = {
    DEVICE_KIND_KIOSK: vol.Schema(
        {
            vol.Optional(SETTING_NIGHT_START): _hhmm,
            vol.Optional(SETTING_NIGHT_END): _hhmm,
            vol.Optional(SETTING_MIC_CORNER): _one_of(MIC_CORNERS, "invalid_mic_corner"),
            vol.Optional(SETTING_VOICE_ENABLED): _bool("invalid_voice_enabled"),
            vol.Optional(SETTING_CLOCK_STYLE): _one_of(CLOCK_STYLES, "invalid_clock_style"),
            vol.Optional(SETTING_PRESENCE_SENSOR): _presence_sensor,
        }
    ),
    DEVICE_KIND_TV: vol.Schema(
        {
            vol.Optional(SETTING_BACKGROUND_STYLE): _one_of(
                BACKGROUND_STYLES, "invalid_background_style"
            ),
            vol.Optional(SETTING_WEATHER_ENTITY): _weather_entity,
            vol.Optional(SETTING_CLOCK_STYLE): _one_of(CLOCK_STYLES, "invalid_clock_style"),
            vol.Optional(SETTING_ANIMATIONS): _bool("invalid_animations"),
        }
    ),
}


def default_settings(kind: str) -> dict[str, Any]:
    """A fresh copy of the default settings for a device kind."""
    validate_device_kind(kind)
    return dict(KIOSK_DEFAULTS if kind == DEVICE_KIND_KIOSK else TV_DEFAULTS)


def validate_settings(kind: str, partial: dict) -> dict[str, Any]:
    """Validate some of a device's settings. Unknown keys and bad values raise vol.Invalid."""
    validate_device_kind(kind)
    if not isinstance(partial, dict):
        raise vol.Invalid("invalid_settings")
    if kind == DEVICE_KIND_KIOSK:
        partial = {k: v for k, v in partial.items() if k not in LEGACY_KIOSK_SETTINGS}
    return dict(run_schema(_SETTINGS_SCHEMAS[kind], partial))


def normalize_settings(kind: str, stored: Mapping[str, Any]) -> dict[str, Any]:
    """Stored settings made to fit the kind's schema: unknown keys dropped, defaults filled.

    Known keys keep their stored value without re-validation, so a load never
    fails or silently rewrites a value the owner chose.
    """
    defaults = default_settings(kind)
    known = {getattr(key, "schema", key) for key in _SETTINGS_SCHEMAS[kind].schema}
    kept = {key: value for key, value in stored.items() if key in known}
    return {**defaults, **kept}


_CATALOGUE_ITEM_SCHEMA = vol.Schema(
    {
        vol.Required("id"): validate_catalogue_id,
        vol.Required("kind"): _one_of(CATALOGUE_KINDS, "invalid_kind"),
        vol.Required("label_en"): _text(LABEL_MAX, "invalid_label"),
        vol.Required("label_hi"): _text(LABEL_MAX, "invalid_label"),
        vol.Required("default_on"): _bool("invalid_default_on"),
        vol.Optional("art"): _one_of(ART_KINDS, "invalid_art"),
    }
)


def validate_catalogue_item(data: Any) -> dict[str, Any]:
    """One festival or holiday in the published catalogue."""
    if not isinstance(data, dict):
        raise vol.Invalid("invalid_item")
    if "art" in data and data["art"] not in ART_KINDS:
        # An art kind this server does not know: the item is kept as if the
        # kiosk had sent none, so a newer kiosk never has its catalogue refused.
        data = {key: value for key, value in data.items() if key != "art"}
    return dict(run_schema(_CATALOGUE_ITEM_SCHEMA, data))
