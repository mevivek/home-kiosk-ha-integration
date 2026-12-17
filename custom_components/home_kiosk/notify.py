"""A notify entity per display: Home Assistant's notify action sends a Home Kiosk message.

`notify.send_message` on a display's entity becomes a Home Kiosk announcement
for that display only: shown, not spoken, for one hour. A title, when given,
is put in front of the message ("Title: message"). The 200-character limit
applies to the combined text. Sending to several displays makes one message
per display, each counting toward the limit of 20, so a call can succeed for
some displays and fail for the rest.

Only an administrator, a user allowed to edit Home Kiosk, or an automation (no
user) may send; anyone else is refused with a fixed message. The text is
never logged and never repeated in an error.
"""

from __future__ import annotations

import voluptuous as vol

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .announcements import AnnouncementError
from .auth import is_writer
from .const import DOMAIN, NOTIFY_ANNOUNCE_DURATION_S
from .entity import KioskDeviceEntity
from .store import KioskStore

_REFUSED = "Only an administrator or a user allowed to edit Home Kiosk can send messages to displays."
_INVALID = "The message is not valid: use 1-200 characters, title included."
_LIMIT = "There are already 20 active messages. Cancel one first."
_GONE = "This display is no longer registered."


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up a notify entity for every registered kiosk and TV."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    known: set[str] = set()
    initial_done = False

    def _sync() -> list[NotifyEntity]:
        added: list[NotifyEntity] = []
        known.intersection_update({d.device_id for d in store.devices})
        for device in store.devices:
            if device.device_id not in known:
                known.add(device.device_id)
                added.append(DisplayNotifyEntity(entry, store, device.device_id))
        return added

    initial = _sync()
    initial_done = True
    if initial:
        async_add_entities(initial)

    @callback
    def _on_store_change() -> None:
        if not initial_done:
            return
        if new_entities := _sync():
            async_add_entities(new_entities)

    entry.async_on_unload(store.async_add_listener(_on_store_change))


class DisplayNotifyEntity(KioskDeviceEntity, NotifyEntity):
    """Send a message to this display with Home Assistant's notify action."""

    # The display's own name: notify.<display name>.
    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE

    def __init__(self, entry: ConfigEntry, store: KioskStore, device_id: str) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_notify"

    async def _check_caller(self) -> str | None:
        """The sending user id (None for an automation); refuses anyone who may not write."""
        user_id = self._context.user_id if self._context is not None else None
        if user_id is None:
            return None
        user = await self.hass.auth.async_get_user(user_id)
        if not is_writer(self._entry, user):
            raise HomeAssistantError(_REFUSED)
        return user_id

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Show `message` (after `title`, if any) on this display for one hour."""
        user_id = await self._check_caller()
        if self._store.get_device(self._device_id) is None:
            raise HomeAssistantError(_GONE)
        if not isinstance(message, str) or not message.strip():
            # A title alone is not a message.
            raise HomeAssistantError(_INVALID)
        text = f"{title.strip()}: {message}" if isinstance(title, str) and title.strip() else message
        try:
            self._store.announcements.announce(
                text,
                [self._device_id],
                False,
                NOTIFY_ANNOUNCE_DURATION_S,
                user_id=user_id,
                known_devices=(d.device_id for d in self._store.devices),
            )
        except vol.Invalid:
            raise HomeAssistantError(_INVALID) from None
        except AnnouncementError as err:
            if err.code == "too_many_announcements":
                raise HomeAssistantError(_LIMIT) from None
            raise HomeAssistantError(_GONE) from None
