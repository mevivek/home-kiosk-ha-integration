"""Tests for POST /api/home_kiosk/pair and the admin pairing commands.

All names are invented. The client is unauthenticated; `request.remote` is
patched to pick the caller's address.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta
import logging
import re
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest
from pytest_homeassistant_custom_component.common import CLIENT_ID, MockConfigEntry, MockUser

from custom_components.home_kiosk import const
from custom_components.home_kiosk.const import DOMAIN
from custom_components.home_kiosk.pairing import DATA_PAIRING

from .common import new_id

URL = "/api/home_kiosk/pair"
LAN = "192.168.1.20"
RECV_TIMEOUT = 10
SECRET_NAME = "Ashavari Den"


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

    async def post(body, remote=LAN, raw: bytes | None = None):
        with _remote(remote):
            if raw is not None:
                resp = await http.post(URL, data=raw, headers={"Content-Type": "application/json"})
            else:
                resp = await http.post(URL, json=body)
            assert resp.headers["Content-Type"].startswith("application/json")
            assert resp.headers["Cache-Control"] == "no-store"
            return resp.status, await resp.json()

    return SimpleNamespace(
        entry=entry,
        store=hass.data[DOMAIN][entry.entry_id],
        manager=hass.data[DATA_PAIRING][entry.entry_id],
        post=post,
        admin=await hass_ws_client(hass),
        reader=await hass_ws_client(hass, await _ws_token(hass, reader)),
        ws_for=lambda token: hass_ws_client(hass, token),
    )


async def _call(client, payload: dict) -> dict:
    await client.send_json_auto_id(dict(payload))
    return await client.receive_json(timeout=RECV_TIMEOUT)


def _start(device_id=None):
    return {"action": "start", "device_id": device_id or new_id(), "api_version": 1}


async def _approve(env, code, name="Den TV"):
    return await _call(env.admin, {"type": "home_kiosk/pair_approve", "code": code, "name": name})


async def test_start_returns_code_and_pair_id_shapes(hass, env):
    status, body = await env.post(_start())
    assert status == 200
    assert set(body) == {"pair_id", "code", "expires_in", "poll_interval"}
    assert re.fullmatch(r"^[0-9]{6}$", body["code"])
    assert re.fullmatch(r"^[A-Za-z0-9_-]{43}$", body["pair_id"])
    assert body["expires_in"] == 300
    assert body["poll_interval"] == 3
    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        200,
        {"status": "pending"},
    )


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2001:4860:4860::8888", "not-an-ip"])
async def test_non_local_ip_refused(hass, env, address):
    assert await env.post(_start(), remote=address) == (403, {"error": "not_local"})
    # Refused before any other work: even a bad body gets not_local.
    assert await env.post(None, remote=address, raw=b"{") == (403, {"error": "not_local"})
    assert env.manager.pending() == []


async def test_cloud_remote_ui_refused_even_from_lan(hass, env):
    """A Cloud remote-UI request arrives from a local socket; it is still refused."""
    with patch("custom_components.home_kiosk.http.is_cloud_connection", return_value=True) as cloud:
        assert await env.post(_start()) == (403, {"error": "not_local"})
        assert await env.post(None, raw=b"{") == (403, {"error": "not_local"})
    assert cloud.called
    assert env.manager.pending() == []
    # Not through Cloud: the same LAN caller is served.
    assert (await env.post(_start()))[0] == 200


@pytest.mark.parametrize(
    "address", ["192.168.4.7", "10.1.2.3", "127.0.0.1", "fd00::1", "172.16.0.9", "fe80::1"]
)
async def test_local_ips_allowed(hass, env, address):
    status, _ = await env.post(_start(), remote=address)
    assert status == 200


async def test_max_three_open(hass, env):
    for _ in range(3):
        assert (await env.post(_start()))[0] == 200
    assert await env.post(_start()) == (409, {"error": "too_many_open"})


async def test_same_device_replaces_open(hass, env):
    device_id = new_id()
    _, first = await env.post(_start(device_id))
    await env.post(_start())
    await env.post(_start())
    status, second = await env.post(_start(device_id))
    assert status == 200
    assert await env.post({"action": "poll", "pair_id": first["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )
    assert (await env.post({"action": "poll", "pair_id": second["pair_id"]}))[0] == 200


async def test_code_expires_after_300s(hass, env, freezer):
    _, body = await env.post(_start())
    freezer.tick(timedelta(seconds=300))
    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )


async def test_approve_mints_token_once(hass, env):
    device_id = new_id()
    _, body = await env.post(_start(device_id))
    resp = await _approve(env, body["code"], "Den TV")
    assert resp["success"] is True, resp
    assert resp["result"] == {"device_id": device_id, "name": "Den TV"}

    status, polled = await env.post({"action": "poll", "pair_id": body["pair_id"]})
    assert status == 200
    assert set(polled) == {"status", "token", "device_name"}
    assert polled["status"] == "approved"
    assert polled["device_name"] == "Den TV"
    assert hass.auth.async_validate_access_token(polled["token"]) is not None

    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )


async def test_uncollected_token_revoked_after_120s(hass, env, freezer):
    device_id = new_id()
    _, body = await env.post(_start(device_id))
    assert (await _approve(env, body["code"]))["success"] is True
    refresh_id = env.store.paired_token_id(device_id)
    freezer.tick(timedelta(seconds=120))
    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )
    assert hass.auth.async_get_refresh_token(refresh_id) is None


async def test_five_wrong_codes_cancel_open_pairings(hass, env):
    _, body = await env.post(_start())
    wrong = f"{(int(body['code']) + 1) % 1_000_000:06d}"
    for _ in range(5):
        resp = await _approve(env, wrong)
        assert resp["error"]["code"] == "invalid_code"
    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )
    assert (await _approve(env, body["code"]))["error"]["code"] == "invalid_code"


async def test_rate_limit_start_and_poll(hass, env):
    device_id = new_id()
    for _ in range(6):
        assert (await env.post(_start(device_id)))[0] == 200
    assert await env.post(_start(device_id)) == (429, {"error": "rate_limited"})

    # Another address has its own window.
    status, body = await env.post(_start(device_id), remote="192.168.1.21")
    assert status == 200
    poll = {"action": "poll", "pair_id": body["pair_id"]}
    for _ in range(40):
        assert (await env.post(poll, remote="192.168.1.22"))[0] == 200
    assert await env.post(poll, remote="192.168.1.22") == (429, {"error": "rate_limited"})

    for _ in range(10):
        assert (await env.post({"action": "cancel", "pair_id": "x" * 43}, remote="10.0.0.5"))[0] == 200
    assert await env.post({"action": "cancel", "pair_id": "x" * 43}, remote="10.0.0.5") == (
        429,
        {"error": "rate_limited"},
    )


async def test_rate_limit_window_slides(hass, env, freezer):
    device_id = new_id()
    for _ in range(6):
        await env.post(_start(device_id))
    assert (await env.post(_start(device_id)))[0] == 429
    freezer.tick(timedelta(seconds=60))
    assert (await env.post(_start(device_id)))[0] == 200


async def test_unknown_pair_id_same_answer_as_expired(hass, env, freezer):
    _, expired = await env.post(_start())
    _, collected = await env.post(_start())
    _, cancelled = await env.post(_start())
    assert (await _approve(env, collected["code"]))["success"] is True
    await env.post({"action": "poll", "pair_id": collected["pair_id"]})
    await env.post({"action": "cancel", "pair_id": cancelled["pair_id"]})
    freezer.tick(timedelta(seconds=300))

    answers = set()
    for pair_id in (
        expired["pair_id"],
        collected["pair_id"],
        cancelled["pair_id"],
        "A" * 43,
    ):
        status, body = await env.post({"action": "poll", "pair_id": pair_id})
        answers.add((status, repr(body)))
    assert answers == {(404, repr({"status": "unknown"}))}


async def test_cancel_answers(hass, env):
    _, body = await env.post(_start())
    assert await env.post({"action": "cancel", "pair_id": body["pair_id"]}) == (
        200,
        {"status": "cancelled"},
    )
    assert await env.post({"action": "cancel", "pair_id": "B" * 43}) == (
        200,
        {"status": "cancelled"},
    )
    assert env.manager.pending() == []


@pytest.mark.parametrize(
    "body",
    [
        {"action": "start", "device_id": "not-a-uuid", "api_version": 1},
        {"action": "start", "device_id": new_id().upper(), "api_version": 1},
        {"action": "start", "device_id": new_id()},
        {"action": "start", "device_id": new_id(), "api_version": True},
        {"action": "start", "device_id": new_id(), "api_version": 1, "code": "123456"},
        {"action": "poll"},
        {"action": "poll", "pair_id": 5},
        {"action": "poll", "pair_id": "short"},
        {"action": "poll", "pair_id": "!" * 43},
        {"action": "cancel"},
        {"action": "dance"},
        {},
        [],
        "start",
    ],
)
async def test_bad_requests(hass, env, body):
    assert await env.post(body) == (400, {"error": "bad_request"})


async def test_api_version_mismatch(hass, env):
    assert await env.post({"action": "start", "device_id": new_id(), "api_version": 2}) == (
        426,
        {"error": "api_version"},
    )


async def test_body_too_large_and_bad_json(hass, env):
    big = b'{"action":"start","pad":"' + b"x" * 1024 + b'"}'
    assert await env.post(None, raw=big) == (400, {"error": "bad_request"})
    assert await env.post(None, raw=b"{not json") == (400, {"error": "bad_request"})
    assert await env.post(None, raw=b"\xff\xfe") == (400, {"error": "bad_request"})
    assert await env.post(None, raw=b"") == (400, {"error": "bad_request"})


async def test_paired_tv_is_read_only(hass, env):
    _, body = await env.post(_start())
    assert (await _approve(env, body["code"]))["success"] is True
    _, polled = await env.post({"action": "poll", "pair_id": body["pair_id"]})
    tv = await env.ws_for(polled["token"])

    snap = await _call(tv, {"type": "home_kiosk/snapshot", "api_version": 1})
    assert snap["success"] is True, snap
    applied = await _call(tv, {"type": "home_kiosk/apply", "api_version": 1, "edits": []})
    assert applied["success"] is False
    assert applied["error"]["code"] == "unauthorized"
    for admin_only in ("home_kiosk/pair_pending", "home_kiosk/pair_cancel_all"):
        resp = await _call(tv, {"type": admin_only})
        assert resp["error"]["code"] == "unauthorized"


async def test_admin_commands_require_admin(hass, env):
    _, body = await env.post(_start())
    for payload in (
        {"type": "home_kiosk/pair_pending"},
        {"type": "home_kiosk/pair_approve", "code": body["code"], "name": "Den TV"},
        {"type": "home_kiosk/pair_cancel_all"},
    ):
        resp = await _call(env.reader, payload)
        assert resp["success"] is False
        assert resp["error"]["code"] == "unauthorized"
    # Nothing happened.
    assert len(env.manager.pending()) == 1


async def test_pending_never_lists_codes(hass, env, freezer):
    _, body = await env.post(_start())
    freezer.tick(timedelta(seconds=4))
    resp = await _call(env.admin, {"type": "home_kiosk/pair_pending"})
    assert resp["success"] is True
    assert resp["result"] == {"pending": [{"age_s": 4, "remote": LAN}]}
    assert body["code"] not in repr(resp)
    assert body["pair_id"] not in repr(resp)


async def test_pair_cancel_all_command(hass, env):
    _, body = await env.post(_start())
    resp = await _call(env.admin, {"type": "home_kiosk/pair_cancel_all"})
    assert resp["success"] is True
    assert resp["result"] == {}
    assert await env.post({"action": "poll", "pair_id": body["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )


async def test_approve_formats(hass, env):
    _, body = await env.post(_start())
    for payload in (
        {"type": "home_kiosk/pair_approve", "code": body["code"]},
        {"type": "home_kiosk/pair_approve", "code": body["code"], "name": ""},
        {"type": "home_kiosk/pair_approve", "code": body["code"], "name": "x" * 41},
        {"type": "home_kiosk/pair_approve", "code": 123456, "name": "Den TV"},
    ):
        resp = await _call(env.admin, payload)
        assert resp["error"]["code"] == "invalid_format", payload
    assert (await _approve(env, body["code"]))["success"] is True


async def test_too_many_tvs_command(hass, env):
    for _ in range(3):
        _, body = await env.post(_start())
        assert (await _approve(env, body["code"]))["success"] is True
        await env.post({"action": "poll", "pair_id": body["pair_id"]})
    _, body = await env.post(_start())
    resp = await _approve(env, body["code"])
    assert resp["error"]["code"] == "too_many_tvs"


async def test_remove_device_command_revokes_token(hass, env):
    device_id = new_id()
    _, body = await env.post(_start(device_id))
    await _approve(env, body["code"])
    _, polled = await env.post({"action": "poll", "pair_id": body["pair_id"]})
    resp = await _call(env.admin, {"type": "home_kiosk/remove_device", "device_id": device_id})
    assert resp["success"] is True
    assert hass.auth.async_validate_access_token(polled["token"]) is None


async def test_ha_device_removal_revokes_token(hass, env, hass_ws_client):
    from homeassistant.helpers import device_registry as dr

    device_id = new_id()
    _, body = await env.post(_start(device_id))
    await _approve(env, body["code"])
    _, polled = await env.post({"action": "poll", "pair_id": body["pair_id"]})
    await hass.async_block_till_done()
    reg_dev = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, device_id), env.entry.entry_id
    )
    resp = await _call(
        env.admin,
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": env.entry.entry_id,
            "device_id": reg_dev.id,
        },
    )
    assert resp["success"] is True, resp
    assert hass.auth.async_validate_access_token(polled["token"]) is None


async def test_unload_cancels_and_revokes(hass, env):
    collected_device = new_id()
    _, collected = await env.post(_start(collected_device))
    await _approve(env, collected["code"])
    _, polled = await env.post({"action": "poll", "pair_id": collected["pair_id"]})

    uncollected_device = new_id()
    _, uncollected = await env.post(_start(uncollected_device))
    await _approve(env, uncollected["code"])
    uncollected_refresh = env.store.paired_token_id(uncollected_device)
    _, pending = await env.post(_start())

    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()

    assert hass.auth.async_get_refresh_token(uncollected_refresh) is None
    # A TV that already collected its token keeps working across a reload.
    assert hass.auth.async_validate_access_token(polled["token"]) is not None
    assert DATA_PAIRING not in hass.data or env.entry.entry_id not in hass.data[DATA_PAIRING]

    # The view stays registered but answers that nothing is loaded.
    status, _ = await env.post({"action": "poll", "pair_id": pending["pair_id"]})
    assert status == 404

    assert await hass.config_entries.async_setup(env.entry.entry_id)
    await hass.async_block_till_done()
    assert await env.post({"action": "poll", "pair_id": pending["pair_id"]}) == (
        404,
        {"status": "unknown"},
    )
    assert (await env.post(_start()))[0] == 200


async def test_no_code_or_token_in_logs(hass, env, caplog):
    caplog.set_level(logging.DEBUG)
    device_id = new_id()
    _, body = await env.post(_start(device_id))
    await _approve(env, f"{(int(body['code']) + 1) % 1_000_000:06d}")
    await _call(env.admin, {"type": "home_kiosk/pair_pending"})
    await _approve(env, body["code"], SECRET_NAME)
    _, polled = await env.post({"action": "poll", "pair_id": body["pair_id"]})
    await env.post({"action": "poll", "pair_id": body["pair_id"]})
    await env.post({"action": "cancel", "pair_id": body["pair_id"]})
    await env.post(_start(), remote="8.8.8.8")
    await _call(env.admin, {"type": "home_kiosk/pair_cancel_all"})
    assert await hass.config_entries.async_unload(env.entry.entry_id)
    await hass.async_block_till_done()

    # The test harness's mock storage logs every write (the saved device name
    # included); that is the store's data on disk, not a log line of ours.
    text = "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name != "pytest_homeassistant_custom_component.common"
    )
    for secret in (body["code"], body["pair_id"], polled["token"], SECRET_NAME):
        assert secret not in text
    # Something was logged, so the check is not vacuous.
    assert "Pair approved" in text
    assert "Revoked" in text or "Pair collected" in text
