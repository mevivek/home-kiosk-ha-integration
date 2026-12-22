"""Constants for the Home Kiosk integration."""

from __future__ import annotations

from datetime import timedelta
from types import MappingProxyType
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "home_kiosk"

# The WebSocket API version. Clients on a different major version get
# `api_version_mismatch` and stay read-only.
API_VERSION: Final = 1

# Storage (.storage/home_kiosk).
STORAGE_KEY: Final = "home_kiosk"
STORAGE_VERSION: Final = 1
SAVE_DELAY_SECONDS: Final = 1

# In-memory change log length. It is never saved: after a restart, any client
# behind the restart revision takes a full snapshot.
CHANGE_LOG_SIZE: Final = 1000

# Deletions stay as tombstones this long so offline devices learn of them.
TOMBSTONE_TTL: Final = timedelta(days=30)
PURGE_INTERVAL: Final = timedelta(days=1)

# Limits.
MAX_FAMILY_DATES: Final = 500
# Live dates plus tombstones kept in storage.
MAX_STORED_DATES: Final = 1000
MAX_CATALOGUE: Final = 300
MAX_EDITS_PER_APPLY: Final = 100
MAX_DEVICES: Final = 20
# New device ids one user who is neither a writer nor an admin may register.
MAX_DEVICES_PER_NON_WRITER: Final = 3
# Open home_kiosk/subscribe subscriptions on one WebSocket connection.
MAX_SUBSCRIPTIONS_PER_CONNECTION: Final = 3
# Writer user ids accepted by home_kiosk/set_writers.
MAX_WRITERS: Final = 50
# Keys in one device_settings call (the kiosk has 5 settings).
MAX_SETTINGS_KEYS: Final = 10
EPOCH_MAX: Final = 64
NAME_MAX: Final = 60
DEVICE_NAME_MAX: Final = 40
LABEL_MAX: Final = 80
APP_VERSION_MAX: Final = 40
# Device details a display reports about itself (home_kiosk/device_details).
# Read-only facts: never serials, IMEI, MAC or IP addresses.
DEVICE_DETAIL_TEXT_KEYS: Final = ("manufacturer", "model", "os")
DEVICE_DETAIL_TEXT_MAX: Final = 40
DEVICE_DETAIL_OS_API_MIN: Final = 1
DEVICE_DETAIL_OS_API_MAX: Final = 1000
# Optional abilities this server has, sent in the register result.
FEATURE_DEVICE_DETAILS: Final = "device_details"
# Catalogue items may carry `art` (see ART_KINDS).
FEATURE_ART_KINDS: Final = "art_kinds"
# Announcements: snapshot/subscribe take `device_id` and carry `announcements`.
FEATURE_ANNOUNCEMENTS: Final = "announcements"
SERVER_FEATURES: Final = (FEATURE_DEVICE_DETAILS, FEATURE_ART_KINDS, FEATURE_ANNOUNCEMENTS)

# Announcements: short messages from Home Assistant to displays.
ANNOUNCE_TEXT_MAX: Final = 200
MAX_ANNOUNCEMENTS: Final = 20
ANNOUNCE_DURATION_MAX_S: Final = 30 * 24 * 3600
ANNOUNCE_TARGETS_ALL: Final = "all"
# Messages sent with Home Assistant's notify action show for one hour.
NOTIFY_ANNOUNCE_DURATION_S: Final = 3600
YEAR_MIN: Final = 1900
YEAR_MAX: Final = 2100

# ASCII classes only: Python's \d matches non-ASCII digits.
CATALOGUE_ID_PATTERN: Final = r"^[a-z0-9_]{1,48}$"
TIME_PATTERN: Final = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"

# Family dates.
DATE_KINDS: Final = ("birthday", "anniversary", "other")

# Catalogue and toggles.
CATALOGUE_KINDS: Final = ("festival", "holiday")
TOGGLE_SCOPE_FESTIVAL: Final = "festival"
TOGGLE_SCOPE_HOLIDAY: Final = "holiday"
TOGGLE_SCOPE_ART: Final = "art"
TOGGLE_SCOPE_ART_ALL: Final = "art_all"
# What festival art a catalogue item gets on the kiosk: its own scene, a
# simple sparkle, or none at all (solemn days). Optional on an item.
ART_KIND_SCENE: Final = "scene"
ART_KIND_SPARKLE: Final = "sparkle"
ART_KIND_NONE: Final = "none"
ART_KINDS: Final = (ART_KIND_SCENE, ART_KIND_SPARKLE, ART_KIND_NONE)
TOGGLE_ID_SCOPES: Final = (TOGGLE_SCOPE_FESTIVAL, TOGGLE_SCOPE_HOLIDAY, TOGGLE_SCOPE_ART)

# Edit operations accepted by KioskStore.async_apply.
OP_UPSERT_DATE: Final = "upsert_date"
OP_DELETE_DATE: Final = "delete_date"
OP_SET_TOGGLE: Final = "set_toggle"
OP_SET_DIET: Final = "set_diet"

# Diet (a shared setting).
DIET_OPTIONS: Final = (
    "not_set",
    "vegetarian",
    "jain",
    "eggetarian",
    "non_vegetarian",
    "vegan",
)
DEFAULT_DIET: Final = "not_set"

# Devices and their own settings.
DEVICE_KIND_KIOSK: Final = "kiosk"
DEVICE_KIND_TV: Final = "tv"
DEVICE_KINDS: Final = (DEVICE_KIND_KIOSK, DEVICE_KIND_TV)
DEFAULT_DEVICE_NAMES: Final = MappingProxyType({
    DEVICE_KIND_KIOSK: "Kiosk",
    DEVICE_KIND_TV: "Living room TV",
})

SETTING_NIGHT_START: Final = "night_start"
SETTING_NIGHT_END: Final = "night_end"
SETTING_MIC_CORNER: Final = "mic_corner"
SETTING_VOICE_ENABLED: Final = "voice_enabled"
SETTING_BACKGROUND_STYLE: Final = "background_style"
SETTING_WEATHER_ENTITY: Final = "weather_entity"
SETTING_CLOCK_STYLE: Final = "clock_style"

MIC_CORNERS: Final = ("LEFT", "RIGHT")
# The Android BackgroundStyle enum names.
BACKGROUND_STYLES: Final = ("ATMOSPHERIC", "AURORA", "MINIMAL")
# The Android ClockStyle enum names (kiosk and TV).
CLOCK_STYLES: Final = ("GLASS", "LUMINOUS")
# Empty (no weather) or a weather entity id. ASCII classes only.
WEATHER_ENTITY_PATTERN: Final = r"^weather\.[a-z0-9_]{1,64}$"
WEATHER_ENTITY_MAX: Final = 80

KIOSK_DEFAULTS: Final = MappingProxyType({
    SETTING_NIGHT_START: "23:00",
    SETTING_NIGHT_END: "06:00",
    SETTING_MIC_CORNER: "RIGHT",
    SETTING_VOICE_ENABLED: False,
    SETTING_CLOCK_STYLE: "GLASS",
})
# Keys older kiosk builds may still send; accepted and ignored.
LEGACY_KIOSK_SETTINGS: Final = frozenset({"photo_interval"})
TV_DEFAULTS: Final = MappingProxyType({
    SETTING_BACKGROUND_STYLE: "ATMOSPHERIC",
    SETTING_WEATHER_ENTITY: "weather.home",
    SETTING_CLOCK_STYLE: "GLASS",
})

# WebSocket error codes (fixed; messages never echo input).
ERR_API_VERSION_MISMATCH: Final = "api_version_mismatch"
ERR_UNAUTHORIZED: Final = "unauthorized"
ERR_INVALID_FORMAT: Final = "invalid_format"
ERR_NOT_FOUND: Final = "not_found"
ERR_LIMIT_EXCEEDED: Final = "limit_exceeded"

# TV pairing (POST /api/home_kiosk/pair and the admin pair_* commands).
PAIR_CODE_TTL: Final = 300
PAIR_TOKEN_TTL: Final = 120
PAIR_MAX_OPEN: Final = 3
PAIR_MAX_FAILED: Final = 5
PAIR_POLL_INTERVAL: Final = 3
# Requests per client IP in a sliding 60 s window, per action.
PAIR_RATE: Final = MappingProxyType({"start": 6, "poll": 40, "cancel": 10, "redeem": 10})
PAIR_RATE_WINDOW: Final = 60
TV_USER_NAME: Final = "Home Kiosk TV"
PAIR_BODY_MAX: Final = 1024
# A TV's long-lived token lives 10 years; it is revoked on re-pair or removal.
TV_TOKEN_LIFETIME: Final = timedelta(days=3650)
# The shared TV user's id, kept in the config entry's data.
CONF_TV_USER_ID: Final = "tv_user_id"
ERR_INVALID_CODE: Final = "invalid_code"
ERR_TOO_MANY_TVS: Final = "too_many_tvs"
ERR_TV_USER_NOT_READ_ONLY: Final = "tv_user_not_read_only"
ERR_TV_USER_INACTIVE: Final = "tv_user_inactive"
ERR_TV_USER_NOT_ALLOWED: Final = "tv_user_not_allowed"

# Invite pairing: an admin shows a one-time invite (QR) for 5 minutes; a new
# display redeems it with `POST /api/home_kiosk/pair {"action": "redeem"}`.
INVITE_TTL: Final = 300
INVITE_MAX_OPEN: Final = 3
# Role chosen by the admin who creates the invite, never by the device.
INVITE_ROLE_WRITER: Final = "writer"
INVITE_ROLE_READ_ONLY: Final = "read_only"
INVITE_ROLES: Final = (INVITE_ROLE_WRITER, INVITE_ROLE_READ_ONLY)
# The shared non-admin user writer kiosks sign in as; its id is in entry data.
KIOSK_USER_NAME: Final = "Home Kiosk"
CONF_KIOSK_USER_ID: Final = "kiosk_user_id"
ERR_INVALID_INVITE: Final = "invalid_invite"
ERR_UNAVAILABLE: Final = "unavailable"
ERR_TOO_MANY_DEVICES: Final = "too_many_devices"
ERR_DEVICE_KIND_MISMATCH: Final = "device_kind_mismatch"
ERR_DEVICE_EXISTS: Final = "device_exists"

# Config entry options.
CONF_WRITER_USER_IDS: Final = "writer_user_ids"
DEFAULT_WRITER_USER_NAME: Final = "home-kiosk"

# Calendar, entities and services.
HUB_DEVICE_NAME: Final = "Home Kiosk hub"
CALENDAR_UNIQUE_ID: Final = "home_kiosk_family_dates"
FESTIVAL_ART_UNIQUE_ID: Final = "home_kiosk_festival_art"
DIET_UNIQUE_ID: Final = "home_kiosk_diet"
# Rejection-count attribution for edits made in Home Assistant's Calendar screen.
CALENDAR_UI_USER: Final = "ha_calendar_ui"
# Attribution when a hub entity (switch/select) changes without a Context user id.
HA_UI_USER: Final = "ha_ui"
SERVICE_ADD_DATE: Final = "add_family_date"
SERVICE_UPDATE_DATE: Final = "update_family_date"
SERVICE_DELETE_DATE: Final = "delete_family_date"
SERVICE_ANNOUNCE: Final = "announce"
PANEL_URL_PATH: Final = "home-kiosk"
PANEL_COMPONENT: Final = "home-kiosk-panel"
PANEL_STATIC_URL: Final = "/home_kiosk_static/home-kiosk-panel.js"
PLATFORMS: Final = [
    Platform.CALENDAR,
    Platform.SWITCH,
    Platform.SELECT,
    Platform.TIME,
    Platform.TEXT,
    Platform.SENSOR,
    Platform.NOTIFY,
]
