"""Sidebar admin panel registration and static JS serving."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PANEL_COMPONENT, PANEL_STATIC_URL, PANEL_URL_PATH

_PANEL_JS = Path(__file__).parent / "frontend" / "home-kiosk-panel.js"
# Next to the panel module, so its relative `import("./qrcode.js")` resolves here.
PANEL_QR_STATIC_URL = PANEL_STATIC_URL.rsplit("/", 1)[0] + "/qrcode.js"
_QR_JS = Path(__file__).parent / "frontend" / "qrcode.js"
_MANIFEST = Path(__file__).parent / "manifest.json"
_STATIC_REGISTERED_KEY = f"{DOMAIN}_static_registered"


def _integration_version() -> str:
    try:
        data = json.loads(_MANIFEST.read_text(encoding="utf-8"))
        return str(data.get("version") or "0.1.0")
    except (OSError, ValueError):
        return "0.1.0"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Serve the static JS bundle (once per Home Assistant run) and register the admin panel."""
    if not hass.data.get(_STATIC_REGISTERED_KEY) and getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(PANEL_STATIC_URL, str(_PANEL_JS), cache_headers=True),
                # The panel imports this relative to its own URL when it draws an invite QR.
                StaticPathConfig(PANEL_QR_STATIC_URL, str(_QR_JS), cache_headers=True),
            ]
        )
        hass.data[_STATIC_REGISTERED_KEY] = True

    version = _integration_version()
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=PANEL_COMPONENT,
        sidebar_title="Home Kiosk",
        sidebar_icon="mdi:tablet-dashboard",
        module_url=f"{PANEL_STATIC_URL}?v={version}",
        require_admin=True,
    )


def async_unregister_panel(hass: HomeAssistant) -> None:
    """Remove the Home Kiosk sidebar panel on unload."""
    frontend.async_remove_panel(hass, PANEL_URL_PATH, warn_if_unknown=False)
