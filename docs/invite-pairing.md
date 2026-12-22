# Pair a new kiosk with an invite QR code

Instead of typing a long-lived token, an administrator shows a QR code in the **Home Kiosk** panel and the new kiosk scans it. This page is the contract for the app side (iOS now, Android later).

## Admin side

**Home Kiosk** sidebar panel (admin only) > **Displays** > **Pair a new kiosk**. Choose the kind of kiosk, check the address, choose **Show QR code**. The code works **once** and stops working after **5 minutes**; **Cancel invite** (or leaving the tab) ends it sooner. At most 3 invites are open; a new one replaces the oldest.

| Kind | Role | Home Assistant user | Device kind |
|---|---|---|---|
| Kiosk (can edit) | `writer` | `Home Kiosk` (created on first use; not an admin, local network only, added to the writer list) | `kiosk` |
| Read-only display | `read_only` | `Home Kiosk TV` (the same user TV pairing uses; never a writer) | `tv` |

Only an administrator can create either kind. The scanning device cannot choose its role.

Like any non-admin Home Assistant user, a kiosk token can read entity states and call services; "writer" only means it may change Home Kiosk data (family dates, catalogue, announcements). Each device gets its own long-lived (10 years) token named `Home Kiosk <device_id>`, so one device can be cut off alone: remove the display in the panel (or on its Home Assistant device page), or remove it and pair it again. If an administrator removes the `Home Kiosk` user from the writer list under **Household**, new writer invites are refused (`409 unavailable`) and already paired kiosks become read-only. Removing the integration deletes both users and every token with them.

## The QR payload

A single URL, UTF-8, about 110 characters:

```
homekiosk://invite?v=1&host=<host>&port=<port>&tls=<0|1>&code=<invite>&role=<writer|read_only>
```

| Field | Meaning |
|---|---|
| `v` | Payload version. Always `1`. Refuse a different value. This is not the API version. |
| `host` | Home Assistant host (DNS name or IP), percent-encoded. IPv6 is given without brackets (`fd00%3A%3A1`); add brackets when building a URL. |
| `port` | TCP port, 1-65535 (for example 8123). |
| `tls` | `1`: use `https` and `wss`. `0`: use `http` and `ws`. |
| `code` | The one-time invite secret: 32 characters from `A-Z a-z 0-9 - _`. |
| `role` | `writer` or `read_only`. A display hint only; the server decides. |

The QR holds no token, no user name and no household data. Treat `code` as a secret: do not log it, keep it in memory only and never send it anywhere but the `host` in the QR. Ignore unknown extra fields.

## Redeeming it

`POST {http|https}://<host>:<port>/api/home_kiosk/pair`, `Content-Type: application/json`, no `Authorization` header:

```json
{
  "action": "redeem",
  "invite": "<code>",
  "device_id": "<uuid4, lower case>",
  "device_name": "<1-40 characters>",
  "api_version": 1
}
```

Exactly these fields (extra fields give `400`). Reuse the same `device_id` as `home_kiosk/register`; keep it for the life of the install.

Success, `200` (`Cache-Control: no-store`):

```json
{"token": "<long-lived access token>", "device_id": "...", "name": "...", "role": "writer", "api_version": 1}
```

The token is returned once and is never shown again. Store it in the Keychain (or Android Keystore). Then, **within 120 seconds**, open the WebSocket (`/api/websocket`, authenticate with the token) and send `home_kiosk/register` for this `device_id`. A token that is not used to register in time is revoked, and a device record the redeem created is removed.

| Status | Body | Meaning |
|---|---|---|
| 400 | `{"error":"bad_request"}` | Malformed body, field or name. |
| 403 | `{"error":"not_local"}` | The caller is not on the local network (or came through Home Assistant Cloud). |
| 404 | `{"error":"invalid_invite"}` | Unknown, expired, used or cancelled invite: always the same answer. Ask the admin for a new QR code. Also `{"error":"not_loaded"}` while the integration reloads. |
| 409 | `{"error":"unavailable"}` | The role's user is missing, disabled, an admin, or (writer) no longer in the writer list. The invite is kept. |
| 409 | `{"error":"device_exists"}` | This `device_id` is already registered. The invite is kept and nothing changes. An administrator must remove the display in the panel first, then create a new invite. (A `device_id` redeemed less than 120 seconds ago that never registered may be redeemed again.) |
| 409 | `{"error":"too_many_devices"}` or `{"error":"device_kind_mismatch"}` | Device limit reached, or this `device_id` is already registered as the other kind. The invite is kept. |
| 426 | `{"error":"api_version"}` | Different API version. Checked before the invite, so it is not used up. |
| 429 | `{"error":"rate_limited"}` | More than 10 redeem requests a minute from this address. |

A Home Kiosk integration older than this feature answers `400 bad_request` to `redeem`: tell the user to update the integration.

## Security notes

- Invites are random (192 bits), kept in memory only, single use, expire after 300 seconds on a monotonic clock, and are cancelled when the integration unloads or reloads. They are never logged, never in diagnostics and never in error messages.
- The endpoint is for the local network only and unauthenticated, like TV pairing. Never expose `/api/home_kiosk/pair` through a reverse proxy or tunnel.
- With `tls=0` the token crosses your home network as plain HTTP, exactly as with TV pairing. Use an `https` address if your network is not trusted.
- Home Assistant restarts cancel open invites; create a new one.
- All kiosks paired as `writer` sign in as the one `Home Kiosk` user, so Home Kiosk cannot tell two writer kiosks apart by user. A paired kiosk can act as another kiosk's `device_id` if it knows it. Per-device tokens still let you cut each one off alone.
- Several administrators or browser tabs can show invites at once; closing the QR in one tab cancels only an invite that tab made, but an administrator's **Cancel all** on the pairing card cancels all of them.
