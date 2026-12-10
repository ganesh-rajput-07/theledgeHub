"""Secrets kept on this computer only: sealed with Windows DPAPI (machine scope) on Windows.

A file sealed here can be opened only on the same Windows installation, so copying the data folder (or the
disk) to another computer gives nothing usable. On Linux and macOS (development, tests) the bytes are stored as
they are, with owner-only permissions; the installed product runs on Windows.
"""

import ctypes
import os
import sys
from pathlib import Path

_MAGIC_SEALED, _MAGIC_PLAIN = b"KHS1", b"KHP1"


class SealError(Exception):
    pass


if sys.platform == "win32":  # pragma: no cover - exercised on Windows builds
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32, _kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    _LOCAL_MACHINE, _UI_FORBIDDEN = 0x4, 0x1

    def _call(function, data: bytes, entropy: bytes) -> bytes:
        source = _Blob(
            len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char))
        )
        extra = _Blob(
            len(entropy), ctypes.cast(ctypes.create_string_buffer(entropy, len(entropy)), ctypes.POINTER(ctypes.c_char))
        )
        out = _Blob()
        flags = _UI_FORBIDDEN | (_LOCAL_MACHINE if function is _crypt32.CryptProtectData else 0)
        if not function(ctypes.byref(source), None, ctypes.byref(extra), None, None, flags, ctypes.byref(out)):
            raise SealError(f"Windows DPAPI failed (error {ctypes.GetLastError()})")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def _seal(data: bytes, entropy: bytes) -> bytes:
        return _MAGIC_SEALED + _call(_crypt32.CryptProtectData, data, entropy)

    def _unseal(blob: bytes, entropy: bytes) -> bytes:
        if blob.startswith(_MAGIC_SEALED):
            return _call(_crypt32.CryptUnprotectData, blob[4:], entropy)
        raise SealError("Not sealed on this computer")

else:

    def _seal(data: bytes, entropy: bytes) -> bytes:
        return _MAGIC_PLAIN + data

    def _unseal(blob: bytes, entropy: bytes) -> bytes:
        if blob.startswith(_MAGIC_PLAIN):
            return blob[4:]
        raise SealError("Sealed on Windows; can't be opened here")


def write(path: Path, data: bytes, purpose: str) -> None:
    """Seal `data` for this computer and write it atomically, readable by the owner only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(_seal(data, purpose.encode()))
    os.chmod(temp, 0o600)
    temp.replace(path)


def read(path: Path, purpose: str) -> bytes | None:
    """The unsealed bytes, or None if the file doesn't exist. SealError if it was sealed elsewhere."""
    if not path.is_file():
        return None
    return _unseal(path.read_bytes(), purpose.encode())
