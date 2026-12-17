"""Run the panel's pure date helpers through Node, when Node is installed."""

from __future__ import annotations

from pathlib import Path
import os
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parent.parent
PANEL_JS = ROOT / "custom_components" / "home_kiosk" / "frontend" / "home-kiosk-panel.js"
HELPER_TESTS = Path(__file__).resolve().parent / "panel_helpers.mjs"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_panel_date_helpers():
    result = subprocess.run(
        ["node", str(HELPER_TESTS), str(PANEL_JS)],
        capture_output=True,
        text=True,
        timeout=60,
        env={"TZ": "Asia/Kolkata", "PATH": os.environ.get("PATH", "")},
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    assert "panel helpers ok" in result.stdout
