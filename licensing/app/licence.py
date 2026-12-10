"""Office licences: Ed25519-signed tokens the firm's master computer stores and checks offline.

Only this server holds the private signing key. The app ships the public key(s) and checks the signature, the
audience, the computer and the time windows itself, so a licence can't be forged, edited or moved to another
computer. The signing key is used for nothing else, and each licence names its key (`kid`) so the key can be
replaced later while older licences keep working until they are renewed.

Time windows carried by every licence (all instants, UTC):

    access_until   end of the last paid day + grace days, at midnight India time: work stops after this
    export_until   access_until + export days: until then the owner can still export their data
    offline_until  issue time + the firm's offline days: the master must reach this server before this
"""

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from app.config import get_settings
from app.money import IST

ISSUER = "knowledgehub-licensing"
AUDIENCE = "knowledgehub-office"


class LicenceKeyMissing(RuntimeError):
    pass


# ------------------------------------------------------------------ signing key


def generate_keypair(private_path: Path) -> str:
    """Write a new private key (owner-only permissions) and return the public key PEM."""
    key = Ed25519PrivateKey.generate()
    private_path.parent.mkdir(parents=True, exist_ok=True)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    private_path.touch(mode=0o600, exist_ok=False)
    private_path.write_bytes(pem)
    return public_pem(key.public_key())


def public_pem(key: Ed25519PublicKey) -> str:
    return key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


@lru_cache
def private_key() -> Ed25519PrivateKey:
    path = Path(get_settings().licence_private_key_file)
    if not path.is_file():
        raise LicenceKeyMissing(f"Licence signing key not found at {path}. Run: python -m app.cli generate-keys")
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise LicenceKeyMissing("The licence signing key must be an Ed25519 key.")
    return key


def key_id(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


# ------------------------------------------------------------------ computers and their device keys


def machine_hash(machine_id: str) -> str:
    return hashlib.sha256(f"kh-machine:{machine_id}".encode()).hexdigest()


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def device_public_key(encoded: str) -> Ed25519PublicKey:
    """The master's device key as sent by the app: 32 raw bytes, base64url. Raises ValueError if malformed."""
    try:
        raw = _b64decode(encoded)
    except (ValueError, TypeError) as error:
        raise ValueError("Device key is not valid base64") from error
    if len(raw) != 32:
        raise ValueError("Device key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


def signed_message(body: dict) -> bytes:
    """The exact bytes the app signs: the request body without its signature, as canonical JSON."""
    return json.dumps(
        {k: v for k, v in body.items() if k != "signature"}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def signature_valid(device_key: str, body: dict) -> bool:
    try:
        device_public_key(device_key).verify(_b64decode(str(body.get("signature", ""))), signed_message(body))
    except (InvalidSignature, ValueError, TypeError):
        return False
    return True


# ------------------------------------------------------------------ time windows and issuing


def end_of_day(last_day: date) -> datetime:
    """Midnight India time after `last_day`, in UTC: the moment that day is over."""
    return datetime.combine(last_day + timedelta(days=1), time(0, 0), tzinfo=IST).astimezone(UTC)


@dataclass(frozen=True)
class Windows:
    access_until: datetime
    export_until: datetime
    offline_until: datetime


def windows(*, ends_on: date, grace_days: int, export_days: int, offline_days: int, now: datetime) -> Windows:
    access = end_of_day(ends_on + timedelta(days=grace_days))
    return Windows(
        access_until=access,
        export_until=access + timedelta(days=export_days),
        offline_until=now + timedelta(days=offline_days),
    )


def issue(*, claims: dict, span: Windows, now: datetime) -> str:
    """Sign a licence. It stays a valid token until the export window closes; the app applies the other windows."""
    key = private_key()
    payload = {
        **claims,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()) - 300,
        "exp": int(max(span.export_until, now + timedelta(hours=1)).timestamp()),
        "access_until": int(span.access_until.timestamp()),
        "export_until": int(span.export_until.timestamp()),
        "offline_until": int(span.offline_until.timestamp()),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, key, algorithm="EdDSA", headers={"kid": key_id(key.public_key())})


def verify(token: str, public_key_pem: str, machine: str) -> dict:
    """Reference check for the app (it does the same on its side). Raises jwt.InvalidTokenError."""
    key = serialization.load_pem_public_key(public_key_pem.encode())
    claims = jwt.decode(
        token,
        key,
        algorithms=["EdDSA"],
        audience=AUDIENCE,
        issuer=ISSUER,
        options={"require": ["exp", "iat", "aud", "iss", "sub", "mid", "access_until", "offline_until"]},
    )
    if claims["mid"] != machine:
        raise jwt.InvalidTokenError("Licence belongs to another computer")
    return claims
