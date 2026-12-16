"""Shared fixtures for the Kitchen Kiosk tests."""

from __future__ import annotations

import importlib.util
import sys
import types

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let Home Assistant load custom_components/kitchen_kiosk in every test."""
    return


@pytest.fixture(autouse=True)
def stub_hass_frontend_if_missing(tmp_path):
    """Provide a minimal `hass_frontend` root when pytest-homeassistant-custom-component omits it."""
    if importlib.util.find_spec("hass_frontend") is not None:
        yield
        return
    root = tmp_path / "hass_frontend"
    for subdir in ("static", "frontend_latest", "frontend_es5"):
        (root / subdir).mkdir(parents=True, exist_ok=True)
    for filename in (
        "service_worker.js",
        "sw-modern.js",
        "sw-modern.js.map",
        "sw-legacy.js",
        "sw-legacy.js.map",
        "robots.txt",
        "onboarding.html",
        "authorize.html",
    ):
        (root / filename).write_text("", encoding="utf-8")

    mod = types.ModuleType("hass_frontend")
    mod.where = lambda: root  # type: ignore[attr-defined]
    prev = sys.modules.get("hass_frontend")
    sys.modules["hass_frontend"] = mod
    try:
        yield
    finally:
        if prev is None:
            sys.modules.pop("hass_frontend", None)
        else:
            sys.modules["hass_frontend"] = prev
