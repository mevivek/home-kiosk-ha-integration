"""Config flow (one instance) and the options flow (who may write)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import CONF_WRITER_USER_IDS, DEFAULT_WRITER_USER_NAME, DOMAIN


async def _eligible_users(hass: HomeAssistant) -> list[tuple[str, str]]:
    """(id, name) of active, non-system users, sorted by name."""
    users = await hass.auth.async_get_users()
    pairs = [(u.id, u.name or u.id) for u in users if u.is_active and not u.system_generated]
    return sorted(pairs, key=lambda p: (p[1].casefold(), p[0]))


def _schema(users: list[tuple[str, str]], default: list[str]) -> vol.Schema:
    # Stored ids of users who are gone, inactive or system are dropped from the
    # default here; they leave the options for good on the next save.
    allowed = {uid for uid, _ in users}
    return vol.Schema(
        {
            vol.Optional(
                CONF_WRITER_USER_IDS, default=[uid for uid in default if uid in allowed]
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(value=uid, label=name) for uid, name in users],
                    multiple=True,
                )
            )
        }
    )


class KitchenKioskConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up Kitchen Kiosk once per Home Assistant."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        users = await _eligible_users(self.hass)
        if user_input is not None:
            return self.async_create_entry(
                title="Kitchen Kiosk",
                data={},
                options={CONF_WRITER_USER_IDS: list(user_input[CONF_WRITER_USER_IDS])},
            )
        default = [uid for uid, name in users if name == DEFAULT_WRITER_USER_NAME]
        return self.async_show_form(step_id="user", data_schema=_schema(users, default))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KitchenKioskOptionsFlow()


class KitchenKioskOptionsFlow(OptionsFlow):
    """Choose which users may change shared data (admins always may)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_WRITER_USER_IDS: list(user_input[CONF_WRITER_USER_IDS])}
            )
        users = await _eligible_users(self.hass)
        current = list(self.config_entry.options.get(CONF_WRITER_USER_IDS, []))
        return self.async_show_form(step_id="init", data_schema=_schema(users, current))
