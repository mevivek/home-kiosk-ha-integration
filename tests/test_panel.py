"""Tests for the Kitchen Kiosk sidebar panel registration and static JS."""

from __future__ import annotations

from pathlib import Path
import re

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.kitchen_kiosk.const import DOMAIN, PANEL_STATIC_URL, PANEL_URL_PATH

PANEL_JS = (
    Path(__file__).resolve().parent.parent
    / "custom_components"
    / "kitchen_kiosk"
    / "frontend"
    / "kitchen-kiosk-panel.js"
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
    assert panel.sidebar_title == "Kitchen Kiosk"
    assert panel.sidebar_icon == "mdi:silverware-fork-knife"
    assert panel.config["_panel_custom"]["name"] == "kitchen-kiosk-panel"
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
    assert "class KitchenKioskPanel" in body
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
    await admin_client.send_json_auto_id({"type": "kitchen_kiosk/writers"})
    resp = await admin_client.receive_json()
    assert resp["success"] is True
    assert resp["result"] == {"user_ids": ["u-writer"]}

    other_user = await hass.auth.async_create_user("Guest")
    refresh_token = await hass.auth.async_create_refresh_token(other_user, client_id="test-client")
    other_client = await hass_ws_client(
        hass, hass.auth.async_create_access_token(refresh_token)
    )
    await other_client.send_json_auto_id({"type": "kitchen_kiosk/writers"})
    denied = await other_client.receive_json()
    assert denied["success"] is False
    assert denied["error"]["code"] == "unauthorized"
