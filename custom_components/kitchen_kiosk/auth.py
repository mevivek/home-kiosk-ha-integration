"""The one writer check, shared by the WebSocket API and the services.

An admin may always write. Any other user must be listed in the entry's
`writer_user_ids` option, which is read live on every call (there is no
options update listener).
"""

from __future__ import annotations

from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntry

from .const import CONF_WRITER_USER_IDS


def is_writer(entry: ConfigEntry, user: User | None) -> bool:
    """True for an admin or a user listed in `writer_user_ids`."""
    if user is None:
        return False
    if user.is_admin:
        return True
    writers = entry.options.get(CONF_WRITER_USER_IDS) or []
    return isinstance(writers, list) and user.id in writers
