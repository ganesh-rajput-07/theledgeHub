"""Calls to the licence server. Check-ins and key redemptions are signed with this computer's device key.

Signing: the request body without `signature`, as JSON with sorted keys and no spaces (UTF-8, not escaped), signed
with Ed25519; the server verifies exactly the fields sent. Contract: docs/licensing-guide.md section 7.
"""

import base64
import json
import time
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.licensing import store

UNREACHABLE = "Can't reach the licence server. Check the internet connection and try again."


@dataclass
class ServerRefusal(Exception):
    status: int
    code: str
    message: str

    def __str__(self) -> str:
        return self.message


class ServerUnreachable(Exception):
    pass


def signed_message(body: dict) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sign(body: dict) -> dict:
    signature = store.device_private_key().sign(signed_message(body))
    return body | {"signature": base64.urlsafe_b64encode(signature).decode().rstrip("=")}


def next_seq(state: dict) -> int:
    """Always higher than any counter sent before: the stored one + 1, or the time in ms if that is higher
    (so a restored older state file still sends a fresh counter)."""
    return max(int(state.get("seq", 0)) + 1, int(time.time() * 1000))


def post(path: str, body: dict) -> dict:
    settings = get_settings()
    try:
        response = httpx.post(
            f"{settings.licence_server_url.rstrip('/')}/api/app/v1/{path}",
            json=body,
            timeout=settings.licence_timeout_seconds,
        )
    except httpx.HTTPError:
        raise ServerUnreachable(UNREACHABLE) from None
    try:
        reply = response.json()
    except ValueError:
        raise ServerRefusal(
            502, "bad_response", "The licence server sent an unexpected reply. Try again later."
        ) from None
    if response.status_code != 200:
        status = response.status_code if 400 <= response.status_code < 600 else 502
        raise ServerRefusal(status, str(reply.get("code", "refused")), str(reply.get("message", "Refused.")))
    if not isinstance(reply, dict) or not isinstance(reply.get("licence"), str):
        raise ServerRefusal(502, "bad_response", "The licence server sent an unexpected reply. Try again later.")
    return reply
