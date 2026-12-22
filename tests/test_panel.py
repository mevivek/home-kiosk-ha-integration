"""Tests for the Home Kiosk sidebar panel registration and static JS."""

from __future__ import annotations

import asyncio
import builtins
import json
from pathlib import Path
import re
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.home_kiosk.const import CLOCK_STYLES, DOMAIN, PANEL_STATIC_URL, PANEL_URL_PATH

PANEL_JS = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "home_kiosk"
    / "frontend"
    / "home-kiosk-panel.js"
)


async def test_panel_registered_admin_only_and_removed_on_unload(hass):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    panels = hass.data.get("frontend_panels", {})
    assert PANEL_URL_PATH in panels
    panel = panels[PANEL_URL_PATH]
    assert panel.require_admin is True
    assert panel.sidebar_title == "Home Kiosk"
    assert panel.sidebar_icon == "mdi:tablet-dashboard"
    assert panel.config["_panel_custom"]["name"] == "home-kiosk-panel"
    assert panel.config["_panel_custom"]["module_url"].startswith(f"{PANEL_STATIC_URL}?v=")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH not in hass.data.get("frontend_panels", {})

    # Reload re-registers cleanly without static path collision.
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH in hass.data.get("frontend_panels", {})


async def test_static_js_served(hass, hass_client):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    client = await hass_client()
    resp = await client.get(PANEL_STATIC_URL)
    assert resp.status == 200
    body = await resp.text()
    assert "class HomeKioskPanel" in body
    assert body == PANEL_JS.read_text(encoding="utf-8")


def test_js_has_no_external_urls():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "http://" not in source
    assert "https://" not in source
    assert not re.search(r"import\s+[^'\"]*['\"](?:https?:|//)", source)
    assert "innerHTML" not in source


async def test_writers_ws_admin_only(hass, hass_ws_client, hass_admin_user):
    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": ["u-writer"]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    admin_client = await hass_ws_client(hass)
    await admin_client.send_json_auto_id({"type": "home_kiosk/writers"})
    resp = await admin_client.receive_json()
    assert resp["success"] is True
    assert resp["result"] == {"user_ids": ["u-writer"], "tv_user_id": None}

    other_user = await hass.auth.async_create_user("Guest")
    refresh_token = await hass.auth.async_create_refresh_token(other_user, client_id="test-client")
    other_client = await hass_ws_client(
        hass, hass.auth.async_create_access_token(refresh_token)
    )
    await other_client.send_json_auto_id({"type": "home_kiosk/writers"})
    denied = await other_client.receive_json()
    assert denied["success"] is False
    assert denied["error"]["code"] == "unauthorized"


def test_panel_has_pair_section():
    source = PANEL_JS.read_text(encoding="utf-8")
    for command in (
        "home_kiosk/pair_pending",
        "home_kiosk/pair_approve",
        "home_kiosk/pair_cancel_all",
    ):
        assert command in source
    assert 'inputmode' in source and "[0-9]{6}" in source
    assert "e.g. Living room" in source
    assert "Pair a TV" in source
    assert "Living room TV" not in source
    assert "That code is not waiting. Check the TV." in source
    assert "This TV user already has 3 displays." in source
    assert "The Home Kiosk TV user is turned off in Home Assistant." in source
    assert "The Home Kiosk TV user must not be an admin or a writer." in source
    # Polling is stopped when the panel is removed.
    assert "clearInterval" in source


def test_panel_writer_picker_leaves_out_the_tv_user():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "writers.tv_user_id" in source
    assert "u.id !== this._tvUserId" in source


def test_panel_keeps_every_websocket_message():
    source = PANEL_JS.read_text(encoding="utf-8")
    for command in (
        "home_kiosk/snapshot",
        "home_kiosk/sync_status",
        "home_kiosk/writers",
        "home_kiosk/subscribe",
        "home_kiosk/apply",
        "home_kiosk/rename_device",
        "home_kiosk/remove_device",
        "home_kiosk/device_settings",
        "home_kiosk/set_writers",
        "config/auth/list",
    ):
        assert f'"{command}"' in source, command
    for op in ("upsert_date", "delete_date", "set_toggle", "set_diet"):
        assert f'op: "{op}"' in source, op
    for setting in (
        "night_start",
        "night_end",
        "mic_corner",
        "voice_enabled",
        "background_style",
        "weather_entity",
        "clock_style",
        "presence_sensor",
    ):
        assert f"{setting}:" in source, setting


def test_panel_presence_sensor_is_kiosk_only_and_uses_the_save_path():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "save({ presence_sensor: " in source
    kiosk_part, tv_part = source.split('} else if (d.kind === "tv") {', 1)
    assert "presence_sensor" in kiosk_part.split("if (isKiosk) {")[-1]
    assert "presence_sensor" not in tv_part.split("this._saveDeviceSetting")[0][:6000]
    assert "Home Assistant sensor that tells this display someone is in the room." in source


def test_panel_clock_styles_match_the_integration():
    source = PANEL_JS.read_text(encoding="utf-8")
    for style in CLOCK_STYLES:
        assert f'["{style}",' in source, style
    assert 'settings.clock_style || "GLASS"' in source


def test_panel_opens_the_sidebar_on_phones():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "set narrow(" in source
    assert '"hass-toggle-menu"' in source
    assert "composed: true" in source


def test_panel_pair_polling_only_on_displays_tab():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert 'this._tab === "displays"' in source


def test_panel_reload_notice_stays_until_dismissed():
    source = PANEL_JS.read_text(encoding="utf-8")
    # The reload notice asks the user to act, so it is sticky, not a fading toast.
    assert '"Home Kiosk reloaded; click Refresh.", false, true' in source


def test_panel_has_no_photo_interval():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "photo_interval" not in source
    assert "PHOTO_INTERVALS" not in source


def test_panel_rename_is_explicit():
    source = PANEL_JS.read_text(encoding="utf-8")
    for needle in (
        "home_kiosk/rename_device",
        "Display renamed.",
        "Enter a name.",
        "Use 40 characters or fewer.",
        "_renameId",
        "Escape",
    ):
        assert needle in source, needle


def test_panel_displays_first_and_optional_pairing():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "A TV is waiting to be paired." in source
    assert "Family dates, festivals and display settings for your Home Kiosk displays." in source
    assert "A kiosk shows up here once it connects to Home Assistant." in source
    assert "Enter a name." in source
    body = source.split("_renderDisplays() {", 1)[1].split("\n  _render", 1)[0]
    assert body.index("this._renderDevice(") < body.index("this._getPairCard()")


def test_panel_phone_layout_and_scrollable_tabs():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "@media (max-width: 420px)" in source
    assert "scrollIntoView" in source
    assert "fade-end" in source and "fade-start" in source
    assert 'typeof ResizeObserver !== "undefined"' in source


def test_panel_shows_device_details():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "Device details" in source
    assert "Not reported" in source
    assert "deviceDetailRows" in source
    assert "registered_at" in source
    assert "d.remote" not in source
    assert "text: d.device_id" not in source


def test_panel_festival_art_states():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "Turn on 'On Home' first" in source
    assert "No art" in source
    assert "Simple sparkle" in source
    assert "artCellState" in source
    assert "aria-describedby" in source


def test_panel_sends_announcements():
    source = PANEL_JS.read_text(encoding="utf-8")
    for needle in (
        "home_kiosk/announce",
        "home_kiosk/announcement_cancel",
        "home_kiosk/announcements",
        "Also speak it",
        "Showing now",
        "Choose at least one display.",
        "clearInterval",
    ):
        assert needle in source, needle


def test_panel_clock_hint_explains_both_styles_and_the_owner_rules():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert 'h("p", { class: "hint", dataset: fk("clock-hint"), text: CLOCK_HINT })' in source
    hint = source.split("const CLOCK_HINT = ", 1)[1].split(";\n", 1)[0]
    assert "Glass" in hint and "Luminous" in hint
    assert "dimmed at night" in hint
    assert "a tap never changes it" in hint
    # The hint is in the shared clock field, so it shows for kiosks and TVs.
    assert source.index("const clockField") < source.index("if (isKiosk) {")


def test_panel_tv_weather_is_a_picker_not_a_typed_box():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "weatherEntityOptions(" in source
    assert "save({ weather_entity: weatherSel.value })" in source
    assert "datalist" not in source
    assert "weatherIn" not in source
    assert 'placeholder: "weather.home"' not in source


def _in_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


async def test_panel_registration_never_reads_the_manifest_in_the_event_loop(hass):
    """Reading manifest.json inside the loop makes Home Assistant log a blocking-call warning."""
    manifest = Path(__file__).resolve().parent.parent / "custom_components" / DOMAIN / "manifest.json"
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    loop_reads: list[str] = []
    real_read_text = Path.read_text
    real_open = builtins.open

    def spy_read_text(self, *args, **kwargs):
        if self.name == "manifest.json" and _in_event_loop():
            loop_reads.append(str(self))
        return real_read_text(self, *args, **kwargs)

    def spy_open(file, *args, **kwargs):
        if Path(str(file)).name == "manifest.json" and _in_event_loop():
            loop_reads.append(str(file))
        return real_open(file, *args, **kwargs)

    entry = MockConfigEntry(domain=DOMAIN, options={"writer_user_ids": []})
    entry.add_to_hass(hass)
    with patch.object(Path, "read_text", spy_read_text), patch("builtins.open", spy_open):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert loop_reads == []
    module_url = hass.data["frontend_panels"][PANEL_URL_PATH].config["_panel_custom"]["module_url"]
    assert module_url == f"{PANEL_STATIC_URL}?v={version}"


async def test_panel_version_falls_back_when_the_integration_is_not_found(hass):
    from homeassistant.loader import IntegrationNotFound

    from custom_components.home_kiosk import panel

    with patch.object(panel, "async_get_integration", side_effect=IntegrationNotFound(DOMAIN)):
        assert await panel._integration_version(hass) == "0.1.0"


async def test_panel_version_falls_back_when_the_manifest_has_no_version(hass):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.home_kiosk import panel

    with patch.object(panel, "async_get_integration", AsyncMock(return_value=SimpleNamespace(version=None))):
        assert await panel._integration_version(hass) == "0.1.0"


def test_panel_tv_animations_switch_is_tv_only_and_uses_the_save_path():
    source = PANEL_JS.read_text(encoding="utf-8")
    assert "save({ animations: animations.checked })" in source
    assert "settings.animations === true" in source
    assert 'text: "Animations"' in source
    assert "Off shows a still picture that updates once a minute." in source
    kiosk_part, tv_part = source.split('} else if (d.kind === "tv") {', 1)
    assert "animations" not in kiosk_part.split("if (isKiosk) {")[-1]
    assert "animations" in tv_part.split("this._saveDeviceSetting")[0]
