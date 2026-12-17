"""Switch entities for festival/holiday visibility, festival art and kiosk voice."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    ART_KIND_NONE,
    DEVICE_KIND_KIOSK,
    DOMAIN,
    FESTIVAL_ART_UNIQUE_ID,
    OP_SET_TOGGLE,
    SETTING_VOICE_ENABLED,
    TOGGLE_SCOPE_ART,
    TOGGLE_SCOPE_ART_ALL,
)
from .entity import KioskDeviceEntity, KioskHubEntity
from .store import KioskStore


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up global switches, catalogue switches and per-kiosk voice switches."""
    store: KioskStore = hass.data[DOMAIN][entry.entry_id]
    ent_reg = er.async_get(hass)

    known_show: dict[tuple[str, str], CatalogueShowSwitch] = {}
    known_art: dict[str, CatalogueArtSwitch] = {}
    known_voice: dict[str, DeviceVoiceSwitch] = {}
    initial_done = False

    def _sync() -> list[SwitchEntity]:
        added: list[SwitchEntity] = []
        catalogue = store.catalogue
        wanted_show = {(item["kind"], item["id"]): item for item in catalogue}
        wanted_art = {item["id"]: item for item in catalogue}

        # Remove switches for dropped catalogue items (keeping toggle values in store).
        for key in list(known_show):
            if key not in wanted_show:
                entity = known_show.pop(key)
                if entity.unique_id and (
                    eid := ent_reg.async_get_entity_id(
                        Platform.SWITCH, DOMAIN, entity.unique_id
                    )
                ):
                    ent_reg.async_remove(eid)

        for cid in list(known_art):
            if cid not in wanted_art:
                entity = known_art.pop(cid)
                if entity.unique_id and (
                    eid := ent_reg.async_get_entity_id(
                        Platform.SWITCH, DOMAIN, entity.unique_id
                    )
                ):
                    ent_reg.async_remove(eid)

        for key, item in wanted_show.items():
            if key not in known_show:
                sw = CatalogueShowSwitch(entry, store, key[0], key[1])
                known_show[key] = sw
                added.append(sw)

        for cid in wanted_art:
            if cid not in known_art:
                art_sw = CatalogueArtSwitch(entry, store, cid)
                known_art[cid] = art_sw
                added.append(art_sw)

        kiosks = {
            device.device_id: device
            for device in store.devices
            if device.kind == DEVICE_KIND_KIOSK
        }
        for device_id in list(known_voice):
            if device_id not in kiosks:
                known_voice.pop(device_id)
        for device_id in kiosks:
            if device_id not in known_voice:
                vsw = DeviceVoiceSwitch(entry, store, device_id)
                known_voice[device_id] = vsw
                added.append(vsw)

        return added

    initial: list[SwitchEntity] = [FestivalArtAllSwitch(entry, store), *_sync()]
    initial_done = True
    async_add_entities(initial)

    @callback
    def _on_store_change() -> None:
        if not initial_done:
            return
        if new_entities := _sync():
            async_add_entities(new_entities)

    entry.async_on_unload(store.async_add_listener(_on_store_change))


class FestivalArtAllSwitch(KioskHubEntity, SwitchEntity):
    """Master switch for festival art across Home."""

    _attr_translation_key = "festival_art"

    def __init__(self, entry: ConfigEntry, store: KioskStore) -> None:
        super().__init__(entry, store)
        self._attr_unique_id = FESTIVAL_ART_UNIQUE_ID
        self.entity_id = f"switch.{FESTIVAL_ART_UNIQUE_ID}"

    @property
    def is_on(self) -> bool:
        """True unless globally disabled in the store."""
        return self._store.toggle_state(TOGGLE_SCOPE_ART_ALL, default=True)

    async def async_turn_on(self, **kwargs) -> None:
        await self._store.async_apply(
            [{"op": OP_SET_TOGGLE, "scope": TOGGLE_SCOPE_ART_ALL, "on": True}],
            self._context_user_id(),
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self._store.async_apply(
            [{"op": OP_SET_TOGGLE, "scope": TOGGLE_SCOPE_ART_ALL, "on": False}],
            self._context_user_id(),
        )


class CatalogueShowSwitch(KioskHubEntity, SwitchEntity):
    """Show/hide toggle for one festival or holiday from the published catalogue."""

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, kind: str, item_id: str
    ) -> None:
        super().__init__(entry, store)
        self._kind = kind
        self._item_id = item_id
        self._attr_unique_id = f"home_kiosk_show_{kind}_{item_id}"

    def _item(self) -> dict | None:
        for item in self._store.catalogue:
            if item["kind"] == self._kind and item["id"] == self._item_id:
                return item
        return None

    @property
    def available(self) -> bool:
        return self._item() is not None

    @property
    def name(self) -> str:
        item = self._item()
        return item["label_en"] if item is not None else self._item_id

    @property
    def is_on(self) -> bool:
        item = self._item()
        default = bool(item["default_on"]) if item is not None else False
        return self._store.toggle_state(self._kind, self._item_id, default=default)

    async def async_turn_on(self, **kwargs) -> None:
        await self._store.async_apply(
            [
                {
                    "op": OP_SET_TOGGLE,
                    "scope": self._kind,
                    "id": self._item_id,
                    "on": True,
                }
            ],
            self._context_user_id(),
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self._store.async_apply(
            [
                {
                    "op": OP_SET_TOGGLE,
                    "scope": self._kind,
                    "id": self._item_id,
                    "on": False,
                }
            ],
            self._context_user_id(),
        )


class CatalogueArtSwitch(KioskHubEntity, SwitchEntity):
    """Per-festival or holiday festival-art toggle."""

    _attr_translation_key = "festival_item_art"

    def __init__(self, entry: ConfigEntry, store: KioskStore, item_id: str) -> None:
        super().__init__(entry, store)
        self._item_id = item_id
        self._attr_unique_id = f"home_kiosk_art_{item_id}"

    def _item(self) -> dict | None:
        for item in self._store.catalogue:
            if item["id"] == self._item_id:
                return item
        return None

    @property
    def available(self) -> bool:
        # An item with no art (a solemn day) never has art to switch.
        item = self._item()
        return item is not None and item.get("art") != ART_KIND_NONE

    @property
    def translation_placeholders(self) -> dict[str, str]:
        item = self._item()
        return {"name": item["label_en"] if item is not None else self._item_id}

    @property
    def is_on(self) -> bool:
        return self._store.toggle_state(TOGGLE_SCOPE_ART, self._item_id, default=True)

    async def async_turn_on(self, **kwargs) -> None:
        await self._store.async_apply(
            [
                {
                    "op": OP_SET_TOGGLE,
                    "scope": TOGGLE_SCOPE_ART,
                    "id": self._item_id,
                    "on": True,
                }
            ],
            self._context_user_id(),
        )

    async def async_turn_off(self, **kwargs) -> None:
        await self._store.async_apply(
            [
                {
                    "op": OP_SET_TOGGLE,
                    "scope": TOGGLE_SCOPE_ART,
                    "id": self._item_id,
                    "on": False,
                }
            ],
            self._context_user_id(),
        )


class DeviceVoiceSwitch(KioskDeviceEntity, SwitchEntity):
    """Per-kiosk voice switch."""

    _attr_translation_key = "voice_enabled"

    def __init__(
        self, entry: ConfigEntry, store: KioskStore, device_id: str
    ) -> None:
        super().__init__(entry, store, device_id)
        self._attr_unique_id = f"home_kiosk_{device_id}_voice_enabled"

    @property
    def is_on(self) -> bool | None:
        device = self._device
        if device is None:
            return None
        return bool(device.settings.get(SETTING_VOICE_ENABLED, False))

    async def async_turn_on(self, **kwargs) -> None:
        await self._apply_setting(SETTING_VOICE_ENABLED, True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._apply_setting(SETTING_VOICE_ENABLED, False)
