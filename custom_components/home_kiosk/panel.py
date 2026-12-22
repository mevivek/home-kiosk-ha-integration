"""Sidebar admin panel registration and static JS serving."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import IntegrationNotFound, async_get_integration

from .const import DOMAIN, PANEL_COMPONENT, PANEL_STATIC_URL, PANEL_URL_PATH

_PANEL_JS = Path(__file__).parent / "frontend" / "home-kiosk-panel.js"
_LOGGER = logging.getLogger(__name__)
_FALLBACK_VERSION = "0.1.0"
_STATIC_REGISTERED_KEY = f"{DOMAIN}_static_registered"


async def _integration_version(hass: HomeAssistant) -> str:
    """The version Home Assistant already loaded from the manifest (no file read here)."""
    try:
        integration = await async_get_integration(hass, DOMAIN)
    except IntegrationNotFound:
        _LOGGER.debug("Integration %s not found; using the fallback panel version", DOMAIN)
        return _FALLBACK_VERSION
    return str(integration.version or _FALLBACK_VERSION)


async def async_register_panel(hass: HomeAssistant) -> None:
    """Serve the static JS bundle (once per Home Assistant run) and register the admin panel."""
    if not hass.data.get(_STATIC_REGISTERED_KEY) and getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(PANEL_STATIC_URL, str(_PANEL_JS), cache_headers=True)]
        )
        hass.data[_STATIC_REGISTERED_KEY] = True

    version = await _integration_version(hass)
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
