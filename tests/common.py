"""Helpers shared by the tests. All names are invented."""

from __future__ import annotations


def date_item(**overrides):
    """A valid family date with an invented name; override any field."""
    item = {
        "id": "3f1c2a7e-8b4d-4c1e-9f2a-1b2c3d4e5f60",
        "name": "Asha",
        "kind": "birthday",
        "month": 4,
        "day": 12,
        "year": 1990,
    }
    item.update(overrides)
    return item


def new_id() -> str:
    """A fresh uuid4 string, as devices and dates use."""
    import uuid

    return str(uuid.uuid4())
