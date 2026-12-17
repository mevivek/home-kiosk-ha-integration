"""Unit tests for PairingManager: codes, expiry, the TV user and its tokens.

All names are invented. The clock is frozen with `freezer`.
"""

from __future__ import annotations

from datetime import timedelta
import re
from types import SimpleNamespace

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN

from custom_components.home_kiosk import const
from custom_components.home_kiosk.const import DOMAIN
from custom_components.home_kiosk.pairing import (
    DATA_PAIRING,
    PairingError,
    PairingManager,
    RateLimiter,
)

from .common import new_id

REMOTE = "192.168.1.20"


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


async def _pair(env, device_id=None, name="Den TV"):
    """Start, approve and collect one pairing. Returns (device_id, token)."""
    device_id = device_id or new_id()
    started = env.manager.start(device_id, REMOTE)
    await env.manager.approve(started["code"], name, env.admin)
    polled = env.manager.poll(started["pair_id"])
    assert polled["status"] == "approved"
    return device_id, polled["token"]


async def test_start_returns_code_and_pair_id_shapes(hass, env):
    started = env.manager.start(new_id(), REMOTE)
    assert re.fullmatch(r"^[0-9]{6}$", started["code"])
    assert re.fullmatch(r"^[A-Za-z0-9_-]{43}$", started["pair_id"])
    assert started["expires_in"] == const.PAIR_CODE_TTL == 300
    assert started["poll_interval"] == const.PAIR_POLL_INTERVAL == 3
    assert env.manager.poll(started["pair_id"]) == {"status": "pending"}


async def test_max_three_open(hass, env):
    for _ in range(const.PAIR_MAX_OPEN):
        env.manager.start(new_id(), REMOTE)
    with pytest.raises(PairingError) as err:
        env.manager.start(new_id(), REMOTE)
    assert err.value.code == "too_many_open"


async def test_same_device_replaces_open(hass, env):
    device_id = new_id()
    first = env.manager.start(device_id, REMOTE)
    env.manager.start(new_id(), REMOTE)
    env.manager.start(new_id(), REMOTE)
    second = env.manager.start(device_id, REMOTE)
    assert env.manager.poll(first["pair_id"]) is None
    assert env.manager.poll(second["pair_id"]) == {"status": "pending"}
    assert len(env.manager.pending()) == 3


async def test_code_expires_after_300s(hass, env, freezer):
    started = env.manager.start(new_id(), REMOTE)
    freezer.tick(timedelta(seconds=299))
    assert env.manager.poll(started["pair_id"]) == {"status": "pending"}
    freezer.tick(timedelta(seconds=1))
    assert env.manager.poll(started["pair_id"]) is None
    with pytest.raises(PairingError) as err:
        await env.manager.approve(started["code"], "Den TV", env.admin)
    assert err.value.code == "invalid_code"


async def test_approve_mints_token_once(hass, env):
    device_id = new_id()
    started = env.manager.start(device_id, REMOTE)
    result = await env.manager.approve(started["code"], "Den TV", env.admin)
    assert result == {"device_id": device_id, "name": "Den TV"}

    polled = env.manager.poll(started["pair_id"])
    assert polled["status"] == "approved"
    assert polled["device_name"] == "Den TV"
    refresh = hass.auth.async_validate_access_token(polled["token"])
    assert refresh is not None
    assert refresh.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN
    assert refresh.client_name == f"Home Kiosk TV {device_id}"
    assert refresh.access_token_expiration == timedelta(days=3650)
    assert env.store.paired_token_id(device_id) == refresh.id

    device = env.store.get_device(device_id)
    assert device.kind == "tv"
    assert device.name == "Den TV"
    assert device.owner_user_id == refresh.user.id

    # Collected: gone for good, and the code cannot be used again.
    assert env.manager.poll(started["pair_id"]) is None
    with pytest.raises(PairingError):
        await env.manager.approve(started["code"], "Den TV", env.admin)


async def test_uncollected_token_revoked_after_120s(hass, env, freezer):
    device_id = new_id()
    started = env.manager.start(device_id, REMOTE)
    await env.manager.approve(started["code"], "Den TV", env.admin)
    refresh_id = env.store.paired_token_id(device_id)
    assert hass.auth.async_get_refresh_token(refresh_id) is not None

    # Nobody polls: the timer alone revokes it.
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.auth.async_get_refresh_token(refresh_id) is None
    assert env.store.paired_token_id(device_id) is None
    # The pairing created the device; an unfinished pairing leaves nothing behind.
    assert env.store.get_device(device_id) is None
    assert env.manager.poll(started["pair_id"]) is None


async def test_five_wrong_codes_cancel_open_pairings(hass, env):
    a = env.manager.start(new_id(), REMOTE)
    b = env.manager.start(new_id(), REMOTE)
    wrong = next(
        f"{n:06d}" for n in range(1_000_000) if f"{n:06d}" not in (a["code"], b["code"])
    )
    for _ in range(const.PAIR_MAX_FAILED - 1):
        with pytest.raises(PairingError) as err:
            await env.manager.approve(wrong, "Den TV", env.admin)
        assert err.value.code == "invalid_code"
    assert len(env.manager.pending()) == 2
    with pytest.raises(PairingError):
        await env.manager.approve(wrong, "Den TV", env.admin)
    assert env.manager.pending() == []
    assert env.manager.poll(a["pair_id"]) is None
    assert env.manager.poll(b["pair_id"]) is None
    with pytest.raises(PairingError):
        await env.manager.approve(a["code"], "Den TV", env.admin)


async def test_malformed_code_counts_as_wrong(hass, env):
    env.manager.start(new_id(), REMOTE)
    for _ in range(const.PAIR_MAX_FAILED):
        with pytest.raises(PairingError):
            await env.manager.approve("12345x", "Den TV", env.admin)
    assert env.manager.pending() == []


async def test_bad_name_refused_before_anything(hass, env):
    started = env.manager.start(new_id(), REMOTE)
    with pytest.raises(vol.Invalid):
        await env.manager.approve(started["code"], "x" * 41, env.admin)
    with pytest.raises(vol.Invalid):
        await env.manager.approve(started["code"], "", env.admin)
    assert env.manager.pending()[0]["remote"] == REMOTE


async def test_tv_user_is_non_admin_local_only_and_not_writer(hass, env):
    await _pair(env)
    user_id = env.entry.data["tv_user_id"]
    user = await hass.auth.async_get_user(user_id)
    assert user.name == const.TV_USER_NAME == "Home Kiosk TV"
    assert user.is_admin is False
    assert user.local_only is True
    assert user.system_generated is False
    assert [g.id for g in user.groups] == ["system-users"]
    assert user_id not in env.entry.options[const.CONF_WRITER_USER_IDS]

    # A second TV shares the same user.
    await _pair(env)
    assert env.entry.data["tv_user_id"] == user_id
    assert sum(1 for u in await hass.auth.async_get_users() if u.name == const.TV_USER_NAME) == 1


async def test_tv_user_listed_as_writer_refuses_approve(hass, env):
    await _pair(env)
    user_id = env.entry.data["tv_user_id"]
    hass.config_entries.async_update_entry(
        env.entry,
        options={const.CONF_WRITER_USER_IDS: [env.writer.id, user_id]},
    )
    started = env.manager.start(new_id(), REMOTE)
    with pytest.raises(PairingError) as err:
        await env.manager.approve(started["code"], "Den TV", env.admin)
    assert err.value.code == "tv_user_not_read_only"


async def test_tv_user_made_admin_refuses_approve(hass, env):
    await _pair(env)
    user = await hass.auth.async_get_user(env.entry.data["tv_user_id"])
    await hass.auth.async_update_user(user, group_ids=[GROUP_ID_ADMIN])
    started = env.manager.start(new_id(), REMOTE)
    with pytest.raises(PairingError) as err:
        await env.manager.approve(started["code"], "Den TV", env.admin)
    assert err.value.code == "tv_user_not_read_only"


async def test_fourth_tv_refused_but_repair_allowed(hass, env):
    devices = [(await _pair(env))[0] for _ in range(3)]
    started = env.manager.start(new_id(), REMOTE)
    with pytest.raises(PairingError) as err:
        await env.manager.approve(started["code"], "Den TV", env.admin)
    assert err.value.code == "too_many_tvs"
    # An existing TV may pair again.
    await _pair(env, devices[0])


async def test_repair_revokes_previous_token(hass, env):
    device_id, first = await _pair(env)
    _, second = await _pair(env, device_id, name="Hall TV")
    assert hass.auth.async_validate_access_token(first) is None
    assert hass.auth.async_validate_access_token(second) is not None
    assert env.store.get_device(device_id).name == "Hall TV"


async def test_remove_device_revokes_token(hass, env):
    device_id, token = await _pair(env)
    await env.store.async_remove_device(device_id)
    assert hass.auth.async_validate_access_token(token) is None
    assert env.store.paired_token_id(device_id) is None


async def test_paired_tokens_persisted(hass, env, hass_storage):
    device_id, token = await _pair(env)
    await env.store.async_shutdown()
    saved = hass_storage[const.STORAGE_KEY]["data"]
    refresh = hass.auth.async_validate_access_token(token)
    assert saved["paired_tokens"] == {device_id: refresh.id}


async def test_cancel_revokes_uncollected(hass, env):
    device_id = new_id()
    started = env.manager.start(device_id, REMOTE)
    await env.manager.approve(started["code"], "Den TV", env.admin)
    refresh_id = env.store.paired_token_id(device_id)
    env.manager.cancel(started["pair_id"])
    assert hass.auth.async_get_refresh_token(refresh_id) is None
    assert env.manager.poll(started["pair_id"]) is None


async def test_restart_replaces_uncollected_and_revokes(hass, env):
    device_id = new_id()
    started = env.manager.start(device_id, REMOTE)
    await env.manager.approve(started["code"], "Den TV", env.admin)
    refresh_id = env.store.paired_token_id(device_id)
    env.manager.start(device_id, REMOTE)
    assert hass.auth.async_get_refresh_token(refresh_id) is None


async def test_pending_never_lists_codes(hass, env, freezer):
    started = env.manager.start(new_id(), REMOTE)
    freezer.tick(timedelta(seconds=7))
    pending = env.manager.pending()
    assert pending == [{"age_s": 7, "remote": REMOTE}]
    assert started["code"] not in repr(pending)
    assert started["pair_id"] not in repr(pending)


async def test_cancel_all_and_shutdown(hass, env):
    device_id = new_id()
    approved = env.manager.start(device_id, REMOTE)
    await env.manager.approve(approved["code"], "Den TV", env.admin)
    refresh_id = env.store.paired_token_id(device_id)
    pending = env.manager.start(new_id(), REMOTE)
    env.manager.cancel_all()
    assert env.manager.pending() == []
    assert env.manager.poll(pending["pair_id"]) is None
    assert hass.auth.async_get_refresh_token(refresh_id) is None
    await env.manager.shutdown()


def test_rate_limiter_sliding_window():
    now = [0.0]
    limiter = RateLimiter({"poll": 2}, window=60, clock=lambda: now[0])
    assert limiter.allow("10.0.0.1", "poll")
    assert limiter.allow("10.0.0.1", "poll")
    assert not limiter.allow("10.0.0.1", "poll")
    # Another client has its own window.
    assert limiter.allow("10.0.0.2", "poll")
    now[0] = 60.0
    assert limiter.allow("10.0.0.1", "poll")


async def test_wall_clock_step_back_does_not_extend_code_or_token(hass, env, freezer):
    """Lifetimes run on the monotonic clock: a wall-clock step back changes nothing."""
    mono = [1000.0]
    manager = PairingManager(hass, env.entry, env.store, clock=lambda: mono[0])

    pending = manager.start(new_id(), REMOTE)
    freezer.move_to("2026-12-16T07:00:00+00:00")  # wall clock one hour back
    mono[0] += const.PAIR_CODE_TTL - 1
    assert manager.poll(pending["pair_id"]) == {"status": "pending"}
    mono[0] += 1
    assert manager.poll(pending["pair_id"]) is None

    device_id = new_id()
    started = manager.start(device_id, REMOTE)
    await manager.approve(started["code"], "Den TV", env.admin)
    refresh_id = env.store.paired_token_id(device_id)
    assert hass.auth.async_get_refresh_token(refresh_id) is not None
    freezer.move_to("2026-12-16T06:00:00+00:00")  # and back again
    mono[0] += const.PAIR_TOKEN_TTL
    assert manager.poll(started["pair_id"]) is None
    assert hass.auth.async_get_refresh_token(refresh_id) is None
    assert env.store.paired_token_id(device_id) is None
    await manager.shutdown()


async def test_wall_clock_step_back_does_not_reset_rate_window(hass, env, freezer):
    mono = [0.0]
    manager = PairingManager(hass, env.entry, env.store, clock=lambda: mono[0])
    for _ in range(const.PAIR_RATE["start"]):
        assert manager.limiter.allow(REMOTE, "start")
    freezer.move_to("2026-12-16T07:00:00+00:00")
    assert not manager.limiter.allow(REMOTE, "start")
    mono[0] += const.PAIR_RATE_WINDOW
    assert manager.limiter.allow(REMOTE, "start")
