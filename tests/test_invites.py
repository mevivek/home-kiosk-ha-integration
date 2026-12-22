"""Unit tests for invite pairing in PairingManager: invites, users, tokens.

All names are invented. The clock is frozen with `freezer` (or a monotonic
clock is injected).
"""

from __future__ import annotations

from datetime import timedelta
import logging
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN

from custom_components.home_kiosk import const
from custom_components.home_kiosk.const import DOMAIN
from custom_components.home_kiosk.pairing import DATA_PAIRING, PairingError, PairingManager

from .common import new_id

INVITE_RE = r"^[A-Za-z0-9_-]{32}$"


@pytest.fixture
async def env(hass, hass_admin_user, freezer):
    freezer.move_to("2026-12-16T08:00:00+00:00")
    writer = MockUser(name="writer-user").add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, options={const.CONF_WRITER_USER_IDS: [writer.id]})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return SimpleNamespace(
        entry=entry,
        store=hass.data[DOMAIN][entry.entry_id],
        manager=hass.data[DATA_PAIRING][entry.entry_id],
        admin=hass_admin_user,
        writer=writer,
    )


async def _invite(env, role="writer", manager=None):
    return (await (manager or env.manager).create_invite(role, env.admin))["invite"]


async def _redeem(env, role="writer", device_id=None, name="Hall kiosk"):
    device_id = device_id or new_id()
    result = await env.manager.redeem(await _invite(env, role), device_id, name)
    return device_id, result["token"]


async def _refused(coro) -> str:
    with pytest.raises(PairingError) as err:
        await coro
    return err.value.code


async def _kiosk_user(hass, env):
    return await hass.auth.async_get_user(env.entry.data[const.CONF_KIOSK_USER_ID])


async def test_create_invite_shape(hass, env):
    for role in ("writer", "read_only"):
        result = await env.manager.create_invite(role, env.admin)
        assert set(result) == {"invite", "expires_in", "role"}
        assert re.fullmatch(INVITE_RE, result["invite"])
        assert result["expires_in"] == const.INVITE_TTL == 300
        assert result["role"] == role
    pending = env.manager.pending_invites()
    assert pending == [{"age_s": 0, "role": "writer"}, {"age_s": 0, "role": "read_only"}]


async def test_create_invite_needs_admin_and_known_role(hass, env):
    assert await _refused(env.manager.create_invite("writer", env.writer)) == "unauthorized"
    assert await _refused(env.manager.create_invite("writer", None)) == "unauthorized"
    for role in ("admin", "", None, 1, "Writer"):
        assert await _refused(env.manager.create_invite(role, env.admin)) == "invalid_format"
    assert env.manager.pending_invites() == []
    assert const.CONF_KIOSK_USER_ID not in env.entry.data


async def test_writer_invite_creates_kiosk_user_once_and_grants_it(hass, env):
    await _invite(env)
    user = await _kiosk_user(hass, env)
    assert user.name == const.KIOSK_USER_NAME == "Home Kiosk"
    assert user.is_admin is False
    assert user.local_only is True
    assert user.system_generated is False
    assert [g.id for g in user.groups] == ["system-users"]
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.writer.id, user.id]

    # Reused, and listed once.
    await _invite(env)
    await _invite(env)
    assert (await _kiosk_user(hass, env)).id == user.id
    assert sum(1 for u in await hass.auth.async_get_users() if u.name == "Home Kiosk") == 1
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.writer.id, user.id]
    assert user.id != env.entry.data.get(const.CONF_TV_USER_ID)


async def test_writer_invite_regrants_a_removed_kiosk_user(hass, env):
    await _invite(env)
    user = await _kiosk_user(hass, env)
    hass.config_entries.async_update_entry(
        env.entry, options={const.CONF_WRITER_USER_IDS: [env.writer.id]}
    )
    await _invite(env)
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.writer.id, user.id]


async def test_read_only_invite_uses_tv_user_and_grants_nothing(hass, env):
    await _invite(env, "read_only")
    tv_user_id = env.entry.data[const.CONF_TV_USER_ID]
    assert tv_user_id not in env.entry.options[const.CONF_WRITER_USER_IDS]
    assert const.CONF_KIOSK_USER_ID not in env.entry.data


async def test_redeem_writer(hass, env):
    device_id = new_id()
    invite = await _invite(env)
    result = await env.manager.redeem(invite, device_id, "Hall kiosk")
    assert set(result) == {"token", "device_id", "name", "role", "api_version"}
    assert result["device_id"] == device_id
    assert result["name"] == "Hall kiosk"
    assert result["role"] == "writer"
    assert result["api_version"] == const.API_VERSION

    refresh = hass.auth.async_validate_access_token(result["token"])
    user = await _kiosk_user(hass, env)
    assert refresh.user.id == user.id
    assert refresh.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
    assert refresh.client_name == f"Home Kiosk {device_id}"
    assert refresh.access_token_expiration == timedelta(days=3650)
    assert env.store.paired_token_id(device_id) == refresh.id
    device = env.store.get_device(device_id)
    assert (device.kind, device.name, device.owner_user_id) == ("kiosk", "Hall kiosk", user.id)


async def test_redeem_read_only(hass, env):
    device_id = new_id()
    invite = await _invite(env, "read_only")
    result = await env.manager.redeem(invite, device_id, "Den TV")
    assert result["role"] == "read_only"
    refresh = hass.auth.async_validate_access_token(result["token"])
    assert refresh.user.id == env.entry.data[const.CONF_TV_USER_ID]
    assert refresh.client_name == f"Home Kiosk TV {device_id}"
    device = env.store.get_device(device_id)
    assert (device.kind, device.name) == ("tv", "Den TV")


async def test_invite_is_single_use(hass, env):
    invite = await _invite(env)
    await env.manager.redeem(invite, new_id(), "Hall kiosk")
    assert await _refused(env.manager.redeem(invite, new_id(), "Hall kiosk")) == "invalid_invite"
    assert env.manager.pending_invites() == []


async def test_invite_expires_after_300s(hass, env, freezer):
    first = await _invite(env)
    second = await _invite(env)
    freezer.tick(timedelta(seconds=299))
    assert env.manager.pending_invites() == [
        {"age_s": 299, "role": "writer"},
        {"age_s": 299, "role": "writer"},
    ]
    await env.manager.redeem(first, new_id(), "Hall kiosk")
    freezer.tick(timedelta(seconds=1))
    assert await _refused(env.manager.redeem(second, new_id(), "Hall kiosk")) == "invalid_invite"
    assert env.manager.open_invites == 0


async def test_invite_expiry_runs_on_the_monotonic_clock(hass, env, freezer):
    mono = [500.0]
    manager = PairingManager(hass, env.entry, env.store, clock=lambda: mono[0])
    invite = await _invite(env, manager=manager)
    freezer.move_to("2026-12-16T07:00:00+00:00")  # wall clock one hour back
    mono[0] += const.INVITE_TTL
    assert await _refused(manager.redeem(invite, new_id(), "Hall kiosk")) == "invalid_invite"
    await manager.shutdown()


async def test_cancel_invites_and_pair_cancel_all(hass, env):
    invite = await _invite(env)
    env.manager.cancel_invites()
    assert await _refused(env.manager.redeem(invite, new_id(), "Hall kiosk")) == "invalid_invite"

    invite = await _invite(env, "read_only")
    env.manager.cancel_all()
    assert env.manager.pending_invites() == []
    assert await _refused(env.manager.redeem(invite, new_id(), "Den TV")) == "invalid_invite"


async def test_new_invite_drops_the_oldest(hass, env):
    invites = [await _invite(env) for _ in range(const.INVITE_MAX_OPEN + 1)]
    assert const.INVITE_MAX_OPEN == 3
    assert env.manager.open_invites == 3
    assert await _refused(env.manager.redeem(invites[0], new_id(), "A")) == "invalid_invite"
    for invite in invites[1:]:
        await env.manager.redeem(invite, new_id(), "B")


@pytest.mark.parametrize(
    "bad", ["", "x", "!" * 32, "A" * 31, "A" * 33, "A" * 32, None, 123, ["A" * 32], "é" * 32]
)
async def test_wrong_or_malformed_invite(hass, env, bad):
    await _invite(env)
    assert await _refused(env.manager.redeem(bad, new_id(), "Hall kiosk")) == "invalid_invite"
    assert env.manager.open_invites == 1


@pytest.mark.parametrize("change", ["inactive", "admin", "not_writer", "deleted"])
async def test_unusable_kiosk_user_refuses_redeem_and_keeps_invite(hass, env, change):
    invite = await _invite(env)
    user = await _kiosk_user(hass, env)
    if change == "inactive":
        await hass.auth.async_update_user(user, is_active=False)
    elif change == "admin":
        await hass.auth.async_update_user(user, group_ids=[GROUP_ID_ADMIN])
    elif change == "not_writer":
        hass.config_entries.async_update_entry(
            env.entry, options={const.CONF_WRITER_USER_IDS: [env.writer.id]}
        )
    else:
        await hass.auth.async_remove_user(user)
    device_id = new_id()
    assert await _refused(env.manager.redeem(invite, device_id, "Hall kiosk")) == "unavailable"
    assert env.manager.open_invites == 1
    assert env.store.get_device(device_id) is None


@pytest.mark.parametrize("change", ["inactive", "admin"])
async def test_unusable_kiosk_user_refuses_writer_invite(hass, env, change):
    await _invite(env)
    user = await _kiosk_user(hass, env)
    if change == "inactive":
        await hass.auth.async_update_user(user, is_active=False)
    else:
        await hass.auth.async_update_user(user, group_ids=[GROUP_ID_ADMIN])
    env.manager.cancel_invites()
    assert await _refused(env.manager.create_invite("writer", env.admin)) == "unavailable"
    assert env.manager.open_invites == 0


async def test_kiosk_user_id_naming_the_tv_user_is_refused(hass, env):
    await _invite(env, "read_only")
    tv_user_id = env.entry.data[const.CONF_TV_USER_ID]
    hass.config_entries.async_update_entry(
        env.entry, data={**env.entry.data, const.CONF_KIOSK_USER_ID: tv_user_id}
    )
    assert await _refused(env.manager.create_invite("writer", env.admin)) == "unavailable"
    assert tv_user_id not in env.entry.options[const.CONF_WRITER_USER_IDS]


async def test_tv_user_made_writer_refuses_read_only(hass, env):
    invite = await _invite(env, "read_only")
    tv_user_id = env.entry.data[const.CONF_TV_USER_ID]
    hass.config_entries.async_update_entry(
        env.entry, options={const.CONF_WRITER_USER_IDS: [env.writer.id, tv_user_id]}
    )
    assert await _refused(env.manager.redeem(invite, new_id(), "Den TV")) == "unavailable"
    assert env.manager.open_invites == 1
    assert (
        await _refused(env.manager.create_invite("read_only", env.admin))
        == "tv_user_not_read_only"
    )


async def test_device_limit_keeps_invite(hass, env):
    for _ in range(const.MAX_DEVICES):
        await env.store.async_register(new_id(), "kiosk", "1.0.0")
    invite = await _invite(env)
    assert await _refused(env.manager.redeem(invite, new_id(), "Hall kiosk")) == "too_many_devices"
    assert env.manager.open_invites == 1


async def test_fourth_read_only_display_refused(hass, env):
    for _ in range(const.MAX_DEVICES_PER_NON_WRITER):
        await _redeem(env, "read_only")
    invite = await _invite(env, "read_only")
    assert await _refused(env.manager.redeem(invite, new_id(), "Den TV")) == "too_many_devices"
    assert env.manager.open_invites == 1


async def test_unconfirmed_token_revoked_after_120s(hass, env, freezer):
    device_id, token = await _redeem(env)
    refresh_id = env.store.paired_token_id(device_id)
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(token) is None
    assert hass.auth.async_get_refresh_token(refresh_id) is None
    assert env.store.paired_token_id(device_id) is None
    # The redeem created the device; an unconfirmed redeem leaves nothing behind.
    assert env.store.get_device(device_id) is None


async def test_confirmed_token_survives(hass, env, freezer):
    device_id, token = await _redeem(env)
    refresh = hass.auth.async_validate_access_token(token)
    # Another user or another token confirms nothing.
    env.manager.confirm(device_id, env.writer.id, refresh.id)
    env.manager.confirm(device_id, refresh.user.id, "0" * 32)
    env.manager.confirm(device_id, refresh.user.id, None)
    env.manager.confirm(new_id(), refresh.user.id, refresh.id)
    env.manager.confirm(device_id, refresh.user.id, refresh.id)
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL + 5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(token) is not None
    assert env.store.get_device(device_id) is not None


async def test_confirm_too_late_revokes(hass, env, freezer):
    mono = [0.0]
    manager = PairingManager(hass, env.entry, env.store, clock=lambda: mono[0])
    device_id = new_id()
    token = (await manager.redeem(await _invite(env, manager=manager), device_id, "A"))["token"]
    refresh = hass.auth.async_validate_access_token(token)
    mono[0] += const.PAIR_TOKEN_TTL
    manager.confirm(device_id, refresh.user.id, refresh.id)
    assert hass.auth.async_validate_access_token(token) is None
    assert env.store.get_device(device_id) is None
    await manager.shutdown()


async def test_shutdown_revokes_unconfirmed_keeps_confirmed(hass, env):
    kept_id, kept = await _redeem(env)
    refresh = hass.auth.async_validate_access_token(kept)
    env.manager.confirm(kept_id, refresh.user.id, refresh.id)
    gone_id, gone = await _redeem(env, "read_only")
    invite = await _invite(env)
    await env.manager.shutdown()
    assert hass.auth.async_validate_access_token(kept) is not None
    assert hass.auth.async_validate_access_token(gone) is None
    assert env.store.get_device(gone_id) is None
    assert env.manager.open_invites == 0
    assert await _refused(env.manager.redeem(invite, new_id(), "A")) == "invalid_invite"


async def test_reprs_never_show_secrets(hass, env):
    invite = await _invite(env)
    device_id, token = await _redeem(env)
    texts = [repr(i) for i in env.manager._invites]
    texts += [repr(r) for r in env.manager._unconfirmed.values()]
    texts.append(repr(env.manager.pending_invites()))
    assert texts
    joined = "\n".join(texts)
    refresh = hass.auth.async_validate_access_token(token)
    for secret in (invite, token, device_id, refresh.id):
        assert secret not in joined


def _confirm(hass, env, device_id, token):
    refresh = hass.auth.async_validate_access_token(token)
    env.manager.confirm(device_id, refresh.user.id, refresh.id)


def _token_names(user) -> list[str]:
    return [t.client_name for t in user.refresh_tokens.values()]


@pytest.mark.parametrize("owner", ["writer", "admin"])
async def test_device_of_another_user_is_not_taken_over(hass, env, owner):
    user = env.writer if owner == "writer" else env.admin
    device_id = new_id()
    await env.store.async_register(device_id, "kiosk", "1.0.0", user_id=user.id)
    tv_id = new_id()
    await env.store.async_register(tv_id, "tv", "1.0.0", user_id=user.id)
    writer_invite = await _invite(env)
    read_only_invite = await _invite(env, "read_only")
    kiosk_user = await _kiosk_user(hass, env)
    tv_user = await hass.auth.async_get_user(env.entry.data[const.CONF_TV_USER_ID])
    before = (_token_names(kiosk_user), _token_names(tv_user))
    revision = env.store.revision

    for invite, target in (
        (writer_invite, device_id),
        (writer_invite, tv_id),
        (read_only_invite, device_id),
        (read_only_invite, tv_id),
    ):
        assert await _refused(env.manager.redeem(invite, target, "Taken")) == "device_exists"
    assert env.manager.open_invites == 2
    assert (_token_names(kiosk_user), _token_names(tv_user)) == before
    assert env.store.revision == revision
    for target in (device_id, tv_id):
        device = env.store.get_device(target)
        assert device.owner_user_id == user.id
        assert device.name != "Taken"
        assert env.store.paired_token_id(target) is None
    assert env.manager._unconfirmed == {}


async def test_confirmed_device_needs_removal_before_repair(hass, env):
    device_id, first = await _redeem(env)
    _confirm(hass, env, device_id, first)
    user = await _kiosk_user(hass, env)
    names = _token_names(user)
    invite = await _invite(env)
    assert await _refused(env.manager.redeem(invite, device_id, "Porch kiosk")) == "device_exists"
    assert env.manager.open_invites == 1
    assert _token_names(user) == names
    assert hass.auth.async_validate_access_token(first) is not None
    assert env.store.get_device(device_id).name == "Hall kiosk"

    # Removed by an admin: the old token goes, and the same invite now pairs it.
    await env.store.async_remove_device(device_id)
    assert hass.auth.async_validate_access_token(first) is None
    second = (await env.manager.redeem(invite, device_id, "Porch kiosk"))["token"]
    assert hass.auth.async_validate_access_token(second) is not None
    assert env.store.get_device(device_id).name == "Porch kiosk"
    assert _token_names(user).count(f"Home Kiosk {device_id}") == 1


async def test_paired_tv_is_not_locked_out_by_a_read_only_redeem(hass, env):
    device_id = new_id()
    started = env.manager.start(device_id, "192.168.1.20")
    await env.manager.approve(started["code"], "Den TV", env.admin)
    tv_token = env.manager.poll(started["pair_id"])["token"]
    refresh_id = env.store.paired_token_id(device_id)

    invite = await _invite(env, "read_only")
    assert await _refused(env.manager.redeem(invite, device_id, "Hall TV")) == "device_exists"
    assert hass.auth.async_validate_access_token(tv_token) is not None
    assert env.store.paired_token_id(device_id) == refresh_id
    assert env.store.get_device(device_id).name == "Den TV"
    assert env.manager.open_invites == 1


async def test_retry_of_an_unconfirmed_redeem(hass, env, freezer):
    device_id, first = await _redeem(env)
    first_refresh_id = hass.auth.async_validate_access_token(first).id
    # The answer was lost; the display redeems a fresh invite with the same id.
    _, second = await _redeem(env, "read_only", device_id=device_id, name="Den TV")
    assert hass.auth.async_validate_access_token(first) is None
    assert hass.auth.async_get_refresh_token(first_refresh_id) is None
    assert hass.auth.async_validate_access_token(second) is not None
    device = env.store.get_device(device_id)
    assert (device.kind, device.name) == ("tv", "Den TV")
    assert list(env.manager._unconfirmed) == [device_id]

    # Still unconfirmed after 120 s: the second token and the device go too.
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(second) is None
    assert env.store.get_device(device_id) is None


async def test_wrong_refresh_id_does_not_confirm(hass, env, freezer):
    device_id, token = await _redeem(env)
    user = await _kiosk_user(hass, env)
    other = await hass.auth.async_create_refresh_token(
        user, client_name="Elsewhere", token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
    )
    env.manager.confirm(device_id, user.id, other.id)
    assert device_id in env.manager._unconfirmed
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(token) is None
    assert env.store.get_device(device_id) is None


async def test_pair_cancel_all_revokes_unconfirmed_but_invite_cancel_does_not(hass, env):
    kept_id, kept = await _redeem(env)
    env.manager.cancel_invites()
    assert hass.auth.async_validate_access_token(kept) is not None
    assert env.store.get_device(kept_id) is not None
    assert kept_id in env.manager._unconfirmed

    confirmed_id, confirmed = await _redeem(env, "read_only")
    _confirm(hass, env, confirmed_id, confirmed)
    env.manager.cancel_all()
    assert hass.auth.async_validate_access_token(kept) is None
    assert env.store.get_device(kept_id) is None
    assert env.manager._unconfirmed == {}
    # A confirmed token is not touched.
    assert hass.auth.async_validate_access_token(confirmed) is not None


@pytest.mark.parametrize("where", ["mint", "device"])
async def test_failure_while_minting_rolls_back(hass, env, caplog, where):
    caplog.set_level(logging.DEBUG)
    device_id = new_id()
    invite = await _invite(env)
    user = await _kiosk_user(hass, env)
    client_name = f"Home Kiosk {device_id}"
    boom = RuntimeError(f"failed for {client_name}")
    if where == "mint":
        target = patch.object(hass.auth, "async_create_refresh_token", side_effect=boom)
    else:
        target = patch.object(env.store, "async_add_paired_device", side_effect=boom)
    with target:
        assert await _refused(env.manager.redeem(invite, device_id, "Hall kiosk")) == "unavailable"

    assert client_name not in _token_names(user)
    assert env.store.paired_token_id(device_id) is None
    assert env.store.get_device(device_id) is None
    assert env.manager._unconfirmed == {}
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "Redeem failed" in text
    for secret in (client_name, device_id, invite):
        assert secret not in text
    assert all(r.exc_info is None for r in caplog.records if r.name.startswith("custom_components"))
    # The invite is used up only by a redeem that succeeds.
    token = (await env.manager.redeem(invite, device_id, "Hall kiosk"))["token"]
    assert hass.auth.async_validate_access_token(token) is not None


async def test_new_kiosk_user_drops_the_deleted_ones_id(hass, env):
    await _invite(env)
    old = await _kiosk_user(hass, env)
    await hass.auth.async_remove_user(old)
    await _invite(env)
    new = await _kiosk_user(hass, env)
    assert new.id != old.id
    assert env.entry.options[const.CONF_WRITER_USER_IDS] == [env.writer.id, new.id]
