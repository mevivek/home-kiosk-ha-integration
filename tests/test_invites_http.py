"""Tests for `redeem` on POST /api/home_kiosk/pair and the admin invite commands.

All names are invented. The client is unauthenticated; `request.remote` is
patched to pick the caller's address.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import timedelta
import json
import logging
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    CLIENT_ID,
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from homeassistant.auth.const import GROUP_ID_ADMIN

from custom_components.home_kiosk import const
from custom_components.home_kiosk.const import DOMAIN
from custom_components.home_kiosk.diagnostics import async_get_config_entry_diagnostics
from custom_components.home_kiosk.pairing import DATA_PAIRING

from .common import new_id

URL = "/api/home_kiosk/pair"
LAN = "192.168.1.20"
RECV_TIMEOUT = 10
SECRET_NAME = "Ashavari Porch"
INVALID = (404, '{"error": "invalid_invite"}')


@contextmanager
def _remote(address: str):
    with patch(
        "aiohttp.web_request.BaseRequest.remote",
        new_callable=PropertyMock,
        return_value=address,
    ):
        yield


async def _ws_token(hass, user) -> str:
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return hass.auth.async_create_access_token(refresh)


@pytest.fixture
async def env(hass, hass_client_no_auth, hass_ws_client, hass_admin_user):
    reader = MockUser(name="reader-user").add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, options={const.CONF_WRITER_USER_IDS: []})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    http = await hass_client_no_auth()

    async def post_raw(body, remote=LAN):
        """(status, body text) exactly as sent."""
        with _remote(remote):
            resp = await http.post(URL, json=body)
            assert resp.headers["Content-Type"].startswith("application/json")
            assert resp.headers["Cache-Control"] == "no-store"
            return resp.status, await resp.text()

    async def post(body, remote=LAN):
        status, text = await post_raw(body, remote)
        return status, json.loads(text)

    return SimpleNamespace(
        entry=entry,
        store=hass.data[DOMAIN][entry.entry_id],
        manager=lambda: hass.data[DATA_PAIRING][entry.entry_id],
        post=post,
        post_raw=post_raw,
        http=http,
        admin=await hass_ws_client(hass),
        reader=await hass_ws_client(hass, await _ws_token(hass, reader)),
        ws_for=lambda token: hass_ws_client(hass, token),
    )


async def _call(client, payload: dict) -> dict:
    await client.send_json_auto_id(dict(payload))
    return await client.receive_json(timeout=RECV_TIMEOUT)


async def _create(env, role="writer") -> str:
    resp = await _call(env.admin, {"type": "home_kiosk/invite_create", "role": role})
    assert resp["success"] is True, resp
    return resp["result"]["invite"]


def _redeem(invite, device_id=None, name="Hall kiosk", **extra):
    return {
        "action": "redeem",
        "invite": invite,
        "device_id": device_id or new_id(),
        "device_name": name,
        "api_version": 1,
        **extra,
    }


async def _register(client, device_id, kind):
    return await _call(
        client,
        {"type": "home_kiosk/register", "api_version": 1, "device_id": device_id, "kind": kind},
    )


async def test_writer_redeem_end_to_end(hass, env, freezer):
    device_id = new_id()
    status, body = await env.post(_redeem(await _create(env), device_id))
    assert status == 200
    assert set(body) == {"token", "device_id", "name", "role", "api_version"}
    assert (body["device_id"], body["name"], body["role"], body["api_version"]) == (
        device_id,
        "Hall kiosk",
        "writer",
        1,
    )
    kiosk = await env.ws_for(body["token"])
    registered = await _register(kiosk, device_id, "kiosk")
    assert registered["success"] is True, registered
    assert registered["result"]["name"] == "Hall kiosk"
    applied = await _call(kiosk, {"type": "home_kiosk/apply", "api_version": 1, "edits": []})
    assert applied["success"] is True, applied
    # Not an admin.
    resp = await _call(kiosk, {"type": "home_kiosk/invite_pending"})
    assert resp["error"]["code"] == "unauthorized"

    # Registering confirmed the token: it outlives the 120 s window.
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(body["token"]) is not None
    assert env.store.get_device(device_id) is not None


async def test_read_only_redeem_end_to_end(hass, env):
    device_id = new_id()
    status, body = await env.post(_redeem(await _create(env, "read_only"), device_id, "Den TV"))
    assert status == 200
    assert body["role"] == "read_only"
    tv = await env.ws_for(body["token"])
    assert (await _register(tv, device_id, "tv"))["success"] is True
    applied = await _call(tv, {"type": "home_kiosk/apply", "api_version": 1, "edits": []})
    assert applied["error"]["code"] == "unauthorized"
    assert env.store.get_device(device_id).kind == "tv"


async def test_unconfirmed_token_revoked(hass, env, freezer):
    device_id = new_id()
    _, body = await env.post(_redeem(await _create(env), device_id))
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(body["token"]) is None
    assert env.store.get_device(device_id) is None


async def test_invite_failures_are_byte_identical(hass, env, freezer):
    used = await _create(env)
    assert (await env.post(_redeem(used)))[0] == 200
    cancelled = await _create(env)
    await _call(env.admin, {"type": "home_kiosk/invite_cancel_all"})
    expired = await _create(env)
    freezer.tick(timedelta(seconds=const.INVITE_TTL))
    live = await _create(env)
    wrong = ("B" if live[0] == "A" else "A") + live[1:]

    answers = set()
    bad = (used, cancelled, expired, wrong, "A" * 32, "", "x", "!" * 32, 123, None, [live])
    for n, invite in enumerate(bad):
        # One address each, so the rate limit stays out of it.
        answers.add(await env.post_raw(_redeem(invite), remote=f"10.0.0.{n + 1}"))
    body = _redeem(live)
    del body["invite"]
    answers.add(await env.post_raw(body, remote="10.0.1.1"))
    assert answers == {INVALID}
    # The live invite still works.
    assert (await env.post(_redeem(live)))[0] == 200


async def test_redeem_rate_limit(hass, env):
    for _ in range(const.PAIR_RATE["redeem"]):
        assert (await env.post_raw(_redeem("A" * 32))) == INVALID
    assert await env.post(_redeem("A" * 32)) == (429, {"error": "rate_limited"})
    invite = await _create(env)
    assert await env.post(_redeem(invite)) == (429, {"error": "rate_limited"})
    # Another address has its own window, and the invite was not used up.
    assert (await env.post(_redeem(invite), remote="192.168.1.21"))[0] == 200


@pytest.mark.parametrize("version", [2, 0, -1])
async def test_api_version_mismatch_does_not_use_the_invite(hass, env, version):
    invite = await _create(env)
    assert await env.post(_redeem(invite, api_version=version)) == (426, {"error": "api_version"})
    # 426 even for a wrong invite: the invite is not looked at.
    assert await env.post(_redeem("A" * 32, api_version=version)) == (426, {"error": "api_version"})
    assert env.manager().open_invites == 1
    assert (await env.post(_redeem(invite)))[0] == 200


@pytest.mark.parametrize(
    "change",
    [
        {"api_version": True},
        {"api_version": "1"},
        {"api_version": None},
        {"device_id": "not-a-uuid"},
        {"device_id": new_id().upper()},
        {"device_id": None},
        {"device_name": ""},
        {"device_name": "x" * 41},
        {"device_name": None},
        {"device_name": "bad\nname"},
        {"code": "123456"},
        {"pair_id": "A" * 43},
    ],
)
async def test_bad_redeem_requests_keep_the_invite(hass, env, change):
    invite = await _create(env)
    body = {**_redeem(invite), **change}
    assert await env.post(body) == (400, {"error": "bad_request"})
    assert env.manager().open_invites == 1
    assert (await env.post(_redeem(invite)))[0] == 200


async def test_missing_api_version_is_bad_request(hass, env):
    invite = await _create(env)
    body = _redeem(invite)
    del body["api_version"]
    assert await env.post(body) == (400, {"error": "bad_request"})
    assert (await env.post(_redeem(invite)))[0] == 200


@pytest.mark.parametrize("address", ["8.8.8.8", "2001:4860:4860::8888", "not-an-ip"])
async def test_not_local_refused_and_keeps_invite(hass, env, address):
    invite = await _create(env)
    assert await env.post(_redeem(invite), remote=address) == (403, {"error": "not_local"})
    with patch("custom_components.home_kiosk.http.is_cloud_connection", return_value=True):
        assert await env.post(_redeem(invite)) == (403, {"error": "not_local"})
    assert (await env.post(_redeem(invite)))[0] == 200


async def test_unavailable_user_answers_409_and_keeps_invite(hass, env):
    invite = await _create(env)
    user = await hass.auth.async_get_user(env.entry.data[const.CONF_KIOSK_USER_ID])
    await hass.auth.async_update_user(user, group_ids=[GROUP_ID_ADMIN])
    device_id = new_id()
    assert await env.post(_redeem(invite, device_id)) == (409, {"error": "unavailable"})
    assert env.store.get_device(device_id) is None
    await hass.auth.async_update_user(user, group_ids=["system-users"])
    assert (await env.post(_redeem(invite, device_id)))[0] == 200


async def test_known_device_and_device_limit_answer_409(hass, env):
    tv_id = new_id()
    await env.store.async_register(tv_id, "tv", "1.0.0")
    invite = await _create(env)
    assert await env.post(_redeem(invite, tv_id)) == (409, {"error": "device_exists"})
    for _ in range(const.MAX_DEVICES - 1):
        await env.store.async_register(new_id(), "kiosk", "1.0.0")
    assert await env.post(_redeem(invite)) == (409, {"error": "too_many_devices"})
    assert env.manager().open_invites == 1


async def test_invite_commands_require_admin(hass, env):
    for payload in (
        {"type": "home_kiosk/invite_create", "role": "writer"},
        {"type": "home_kiosk/invite_create", "role": "read_only"},
        {"type": "home_kiosk/invite_pending"},
        {"type": "home_kiosk/invite_cancel_all"},
    ):
        resp = await _call(env.reader, payload)
        assert resp["success"] is False
        assert resp["error"]["code"] == "unauthorized"
    assert env.manager().open_invites == 0
    assert const.CONF_KIOSK_USER_ID not in env.entry.data


async def test_invite_create_formats(hass, env):
    for payload in (
        {"type": "home_kiosk/invite_create"},
        {"type": "home_kiosk/invite_create", "role": "admin"},
        {"type": "home_kiosk/invite_create", "role": 1},
        {"type": "home_kiosk/invite_create", "role": "writer", "extra": 1},
    ):
        resp = await _call(env.admin, payload)
        assert resp["error"]["code"] == "invalid_format", payload
    resp = await _call(env.admin, {"type": "home_kiosk/invite_create", "role": "writer"})
    assert resp["result"]["expires_in"] == 300
    assert resp["result"]["role"] == "writer"


async def test_invite_pending_and_cancel_all(hass, env, freezer):
    invite = await _create(env)
    freezer.tick(timedelta(seconds=4))
    resp = await _call(env.admin, {"type": "home_kiosk/invite_pending"})
    assert resp["result"] == {"pending": [{"age_s": 4, "role": "writer"}]}
    assert invite not in repr(resp)
    resp = await _call(env.admin, {"type": "home_kiosk/invite_cancel_all"})
    assert resp["result"] == {}
    assert (await env.post_raw(_redeem(invite))) == INVALID

    # pair_cancel_all cancels invites too.
    invite = await _create(env, "read_only")
    assert (await _call(env.admin, {"type": "home_kiosk/pair_cancel_all"}))["success"] is True
    assert (await env.post_raw(_redeem(invite))) == INVALID


async def test_writers_lists_the_kiosk_user(hass, env):
    await _create(env)
    kiosk_user_id = env.entry.data[const.CONF_KIOSK_USER_ID]
    resp = await _call(env.admin, {"type": "home_kiosk/writers"})
    assert resp["result"] == {
        "user_ids": [kiosk_user_id],
        "tv_user_id": None,
        "kiosk_user_id": kiosk_user_id,
    }
    # Still refused: the TV user as a writer.
    await _create(env, "read_only")
    tv_user_id = env.entry.data[const.CONF_TV_USER_ID]
    resp = await _call(
        env.admin, {"type": "home_kiosk/set_writers", "user_ids": [kiosk_user_id, tv_user_id]}
    )
    assert resp["error"]["code"] == "tv_user_not_allowed"


async def test_repair_needs_removal_first(hass, env):
    device_id = new_id()
    _, first = await env.post(_redeem(await _create(env), device_id))
    kiosk = await env.ws_for(first["token"])
    assert (await _register(kiosk, device_id, "kiosk"))["success"]
    await kiosk.close()
    invite = await _create(env)
    assert await env.post(_redeem(invite, device_id, "Porch kiosk")) == (
        409,
        {"error": "device_exists"},
    )
    assert hass.auth.async_validate_access_token(first["token"]) is not None
    resp = await _call(env.admin, {"type": "home_kiosk/remove_device", "device_id": device_id})
    assert resp["success"] is True
    assert hass.auth.async_validate_access_token(first["token"]) is None
    status, second = await env.post(_redeem(invite, device_id, "Porch kiosk"))
    assert status == 200
    assert hass.auth.async_validate_access_token(second["token"]) is not None


async def test_concurrent_redeems_of_one_invite(hass, env):
    invite = await _create(env)
    with _remote(LAN):
        responses = await asyncio.gather(
            env.http.post(URL, json=_redeem(invite)),
            env.http.post(URL, json=_redeem(invite)),
        )
        answers = sorted([(r.status, await r.text()) for r in responses])
    assert answers[0][0] == 200
    assert answers[1] == INVALID
    assert len(env.store.devices) == 1


async def test_other_token_of_the_kiosk_user_does_not_confirm(hass, env, freezer):
    device_id = new_id()
    _, body = await env.post(_redeem(await _create(env), device_id))
    user = await hass.auth.async_get_user(env.entry.data[const.CONF_KIOSK_USER_ID])
    other = await env.ws_for(await _ws_token(hass, user))
    assert (await _register(other, device_id, "kiosk"))["success"] is True
    await other.close()
    freezer.tick(timedelta(seconds=const.PAIR_TOKEN_TTL))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(body["token"]) is None
    assert env.store.get_device(device_id) is None


async def test_unload_cancels_invites_and_unconfirmed(hass, env):
    confirmed_id = new_id()
    _, confirmed = await env.post(_redeem(await _create(env), confirmed_id))
    assert (await _register(await env.ws_for(confirmed["token"]), confirmed_id, "kiosk"))[
        "success"
    ]
    unconfirmed_id = new_id()
    _, unconfirmed = await env.post(_redeem(await _create(env, "read_only"), unconfirmed_id))
    invite = await _create(env)

    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()
    assert hass.auth.async_validate_access_token(confirmed["token"]) is not None
    assert hass.auth.async_validate_access_token(unconfirmed["token"]) is None

    assert await hass.config_entries.async_setup(env.entry.entry_id)
    await hass.async_block_till_done()
    assert (await env.post_raw(_redeem(invite))) == INVALID
    store = hass.data[DOMAIN][env.entry.entry_id]
    assert store.get_device(confirmed_id) is not None
    assert store.get_device(unconfirmed_id) is None


async def test_no_invite_token_or_name_in_logs_or_diagnostics(hass, env, caplog):
    caplog.set_level(logging.DEBUG)
    device_id = new_id()
    invite = await _create(env)
    spare = await _create(env, "read_only")
    await _call(env.admin, {"type": "home_kiosk/invite_pending"})
    await env.post(_redeem("A" * 32))
    await env.post(_redeem(invite, api_version=2))
    _, body = await env.post(_redeem(invite, device_id, SECRET_NAME))
    await env.post(_redeem(invite, device_id, SECRET_NAME))
    await env.post(_redeem(spare), remote="8.8.8.8")

    diagnostics = json.dumps(
        await async_get_config_entry_diagnostics(hass, env.entry), default=str
    )
    assert json.loads(diagnostics)["counts"]["open_invites"] == 1

    await _call(env.admin, {"type": "home_kiosk/invite_cancel_all"})
    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()

    # The test harness's mock storage logs every write (the saved device name
    # included); that is the store's data on disk, not a log line of ours.
    text = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name != "pytest_homeassistant_custom_component.common"
    )
    for secret in (invite, spare, body["token"], SECRET_NAME, device_id):
        assert secret not in text
        assert secret not in diagnostics
    # Something was logged, so the check is not vacuous.
    assert "Invite redeemed" in text
    assert "Redeem refused" in text
    assert "Revoked an unconfirmed" in text
