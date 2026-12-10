"""Which licence-server keys this app trusts, and the check every stored licence must pass.

The public keys are part of the program (TRUSTED_KEYS), so nobody can make the app accept licences signed with
a key of their own. Paste the output of the licence server's `python -m app.cli generate-keys` here, by key id
(`GET /api/app/v1/public-keys` shows both). To replace the key later, add the new one next to the old one, ship
that version, and only then switch the server: licences signed by either key keep working meanwhile.

Outside production (development, tests) a key may also be read from LICENCE_PUBLIC_KEY_FILE; in production that
setting is ignored, so it can't be used to slip in another key.
"""

import hashlib
from functools import lru_cache
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.core.config import get_settings

ISSUER = "knowledgehub-licensing"
AUDIENCE = "knowledgehub-office"

TRUSTED_KEYS: dict[str, str] = {
    # "kid": """-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----\n""",
}


class LicenceInvalid(Exception):
    pass


def key_id(key: Ed25519PublicKey) -> str:
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()[:16]


def _load(pem: str) -> Ed25519PublicKey:
    key = serialization.load_pem_public_key(pem.encode())
    if not isinstance(key, Ed25519PublicKey):
        raise LicenceInvalid("Licence keys must be Ed25519 keys")
    return key


@lru_cache
def trusted() -> dict[str, Ed25519PublicKey]:
    keys = {kid: _load(pem) for kid, pem in TRUSTED_KEYS.items()}
    settings = get_settings()
    path = Path(settings.licence_public_key_file)
    if settings.app_env != "production" and path.is_file():
        key = _load(path.read_text())
        keys[key_id(key)] = key
    return keys


def machine_hash(machine_id: str) -> str:
    """Same derivation as the licence server."""
    return hashlib.sha256(f"kh-machine:{machine_id}".encode()).hexdigest()


def verify(token: str, *, machine_id: str, device_key: str) -> dict:
    """The licence's claims if it was signed by a trusted key for this computer and this installation.

    Times are not checked here (the app applies them with its own clock protection), so an expired licence still
    reads as valid and the app can show "ended on …" and allow export instead of "not set up"."""
    try:
        kid = jwt.get_unverified_header(token).get("kid", "")
    except jwt.InvalidTokenError as error:
        raise LicenceInvalid("The licence file is damaged") from error
    key = trusted().get(kid)
    if key is None:
        raise LicenceInvalid("The licence wasn't issued by KnowledgeHub's licence server")
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["EdDSA"],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={
                "verify_exp": False,
                "verify_nbf": False,
                "require": ["iat", "sub", "mid", "dev", "access_until", "export_until", "offline_until"],
            },
        )
    except jwt.InvalidTokenError as error:
        raise LicenceInvalid(f"The licence could not be verified: {error}") from error
    if claims["mid"] != machine_hash(machine_id):
        raise LicenceInvalid("This licence belongs to another computer")
    if claims["dev"] != device_key:
        raise LicenceInvalid("This licence belongs to another installation")
    return claims
