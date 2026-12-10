"""What the main computer keeps about its licence, in `<storage>/licence/`:

    device.key   this installation's Ed25519 private key (sealed to this computer; never leaves it)
    state.json   the signed licence, this computer's id at the licence server, the request counter, the last refusal
    clock        the latest time this app has seen (sealed, tamper-evident)

The clock record is also kept in a second place (LICENCE_CLOCK_MIRROR, outside the data folder); the app trusts the
later of the two, so restoring one copy doesn't turn the clock back.
"""

import hashlib
import hmac
import json
import threading
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import get_settings
from app.licensing import sealed

_lock = threading.Lock()


def folder() -> Path:
    return Path(get_settings().storage_dir) / "licence"


# ------------------------------------------------------------------ device key


def device_private_key() -> Ed25519PrivateKey:
    """This installation's key, made on first use. A reinstall makes a new one (the owner then sets up again)."""
    path = folder() / "device.key"
    with _lock:
        raw = sealed.read(path, "kh-device-key")
        if raw is None:
            key = Ed25519PrivateKey.generate()
            raw = key.private_bytes(
                serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
            )
            sealed.write(path, raw, "kh-device-key")
        return Ed25519PrivateKey.from_private_bytes(raw)


def device_public_key() -> str:
    """base64url of the raw public key, as the licence server expects it."""
    import base64

    raw = device_private_key().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _clock_mac(value: str) -> str:
    secret = device_private_key().private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    return hmac.new(hashlib.sha256(secret + b"kh-clock").digest(), value.encode(), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ licence state


def load_state() -> dict:
    path = folder() / "state.json"
    try:
        return json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    path = folder() / "state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2))
    temp.replace(path)


def forget() -> None:
    """Remove the licence (not the device key): used when the server says this computer was removed."""
    (folder() / "state.json").unlink(missing_ok=True)


# ------------------------------------------------------------------ clock record


def _clock_paths() -> list[Path]:
    paths = [folder() / "clock"]
    mirror = get_settings().licence_clock_mirror
    if mirror:
        paths.append(Path(mirror).expanduser())
    return paths


def latest_seen() -> datetime | None:
    """The latest trustworthy time recorded in any copy. A copy that was edited (bad MAC) counts as missing."""
    best = None
    for path in _clock_paths():
        try:
            raw = sealed.read(path, "kh-clock")
        except sealed.SealError:
            continue
        if not raw:
            continue
        value, _, mac = raw.decode().partition(":")
        if value.isdigit() and hmac.compare_digest(mac, _clock_mac(value)):
            seen = datetime.fromtimestamp(int(value), UTC)
            best = seen if best is None or seen > best else best
    return best


def record_time(now: datetime) -> None:
    """Move the record forward (never back) in every copy."""
    current = latest_seen()
    if current is not None and now <= current:
        return
    value = str(int(now.timestamp()))
    data = f"{value}:{_clock_mac(value)}".encode()
    for path in _clock_paths():
        try:
            sealed.write(path, data, "kh-clock")
        except OSError:
            continue  # a mirror on a missing drive mustn't stop the app; the other copy still counts
