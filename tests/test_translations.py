"""Every translation has the same keys as strings.json."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "home_kiosk"


def _keys(node: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in node.items():
        path = f"{prefix}.{key}" if prefix else key
        keys |= _keys(value, path) if isinstance(value, dict) else {path}
    return keys


@pytest.mark.parametrize(
    "path", sorted((COMPONENT / "translations").glob("*.json")), ids=lambda p: p.name
)
def test_translation_matches_strings(path: Path) -> None:
    strings = _keys(json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8")))
    translation = _keys(json.loads(path.read_text(encoding="utf-8")))
    assert sorted(strings - translation) == [], "missing"
    assert sorted(translation - strings) == [], "extra"
