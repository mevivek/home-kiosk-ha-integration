# Kitchen Kiosk for Home Assistant

A custom Home Assistant integration (`kitchen_kiosk`) that keeps a kitchen kiosk's common data in Home Assistant: family dates as a calendar, festival and holiday switches, a household diet setting, and per-display settings, served to kiosks and TVs over a versioned WebSocket API.

Work in progress. Not ready to install yet: so far it has the shared store and data model only.

Requires Home Assistant 2026.10.4 or newer.

## Development

The tests use [uv](https://docs.astral.sh/uv/) and `pytest-homeassistant-custom-component`.

```
uv sync
uv run pytest -q
```

Licence: MIT.
