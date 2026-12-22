"""Service keys saved by the Setup tab (2.9.53).

Keys live in Windows Credential Manager, which encrypts them for this Windows
user. They are never written to the app's folder, logs or projects. The rest
of the app keeps reading them from the process environment, so ``load`` copies
the saved ones there when the app starts and ``save`` does it at once: no
restart is needed. Keys set the older way, as Windows user environment
variables, keep working; a key saved in the app is used first.
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone

NAMES = (
    "OPENAI_API_KEY",
    "INSTAGRAM_ACCESS_TOKEN",
)
PREFIX = "MWN Marketing AI/"  # shown in Credential Manager; tests use another
MAX_BYTES = 2560  # Windows' limit for one saved credential


class KeyProblem(ValueError):
    """A pasted key that can't be right, or can't be saved (shown as-is)."""


if sys.platform == "win32":
    import ctypes
    import winreg
    from ctypes import wintypes

    class _Credential(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _advapi.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_Credential)),
    ]
    _advapi.CredReadW.restype = wintypes.BOOL
    _advapi.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    _advapi.CredWriteW.restype = wintypes.BOOL
    _advapi.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi.CredDeleteW.restype = wintypes.BOOL
    _advapi.CredFree.argtypes = [ctypes.c_void_p]
    _advapi.CredFree.restype = None
    _GENERIC, _THIS_COMPUTER, _NOT_FOUND = 1, 2, 1168

    def _read(name: str) -> tuple[str, datetime] | None:
        found = ctypes.POINTER(_Credential)()
        if not _advapi.CredReadW(PREFIX + name, _GENERIC, 0, ctypes.byref(found)):
            return None
        try:
            saved = found.contents
            value = ctypes.string_at(saved.CredentialBlob, saved.CredentialBlobSize)
            ticks = (saved.LastWritten.dwHighDateTime << 32) | saved.LastWritten.dwLowDateTime
            when = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=ticks // 10)
            return value.decode("utf-8", errors="replace"), when.astimezone()
        finally:
            _advapi.CredFree(found)

    def _write(name: str, value: str) -> None:
        blob = value.encode("utf-8")
        credential = _Credential()
        credential.Type = _GENERIC
        credential.TargetName = PREFIX + name
        credential.UserName = name
        credential.Persist = _THIS_COMPUTER
        credential.CredentialBlobSize = len(blob)
        credential.CredentialBlob = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        if not _advapi.CredWriteW(ctypes.byref(credential), 0):
            raise KeyProblem(
                f"Windows could not save the key (error {ctypes.get_last_error()}). "
                "The earlier key was not changed."
            )

    def _delete(name: str) -> None:
        if not _advapi.CredDeleteW(PREFIX + name, _GENERIC, 0):
            error = ctypes.get_last_error()
            if error != _NOT_FOUND:
                raise KeyProblem(f"Windows could not remove the key (error {error}).")

    def windows_value(name: str) -> str:
        """The key as set in Windows now, even if it was added after the app opened."""
        for root, path in (
            (winreg.HKEY_CURRENT_USER, "Environment"),
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
            ),
        ):
            try:
                with winreg.OpenKey(root, path) as opened:
                    value = str(winreg.QueryValueEx(opened, name)[0]).strip()
            except OSError:
                continue
            if value:
                return value
        return ""

else:  # the app is for Windows; this keeps the module importable elsewhere

    def _read(name: str) -> tuple[str, datetime] | None:
        return None

    def _write(name: str, value: str) -> None:
        raise KeyProblem("Keys can only be saved on Windows.")

    def _delete(name: str) -> None:
        return None

    def windows_value(name: str) -> str:
        return ""


def cleaned(name: str, pasted: str) -> str:
    """The key itself from what was pasted, or KeyProblem with what is wrong."""
    value = pasted.strip()
    value = re.sub(rf"^(?:export\s+|set\s+)?{re.escape(name)}\s*=\s*", "", value)
    value = re.sub(r"^Bearer\s+", "", value, flags=re.I).strip().strip("\"'").strip()
    if not value:
        raise KeyProblem("Paste the key first.")
    if re.search(r"\s", value) or not value.isascii() or not value.isprintable():
        raise KeyProblem("This doesn't look like a key: it has spaces or unusual characters.")
    if "*" in value or "..." in value:
        raise KeyProblem("This is a shortened key. Copy the full one from the service's page.")
    if len(value) < 12:
        raise KeyProblem("This is too short to be a key. Copy the whole of it.")
    if len(value) > MAX_BYTES:
        raise KeyProblem("This is too long to be a key.")
    return value


def load() -> None:
    """Use the saved keys in this process and the workers it starts."""
    for name in NAMES:
        saved = _read(name)
        if saved and saved[0]:
            os.environ[name] = saved[0]


def refresh() -> None:
    """Pick up keys added or changed in Windows since the app opened."""
    for name in NAMES:
        if not _read(name):
            value = windows_value(name)
            if value:
                os.environ[name] = value


def value(name: str) -> str:
    return os.environ.get(name, "").strip()


def source(name: str) -> str:
    """Where the key in use comes from: "app", "windows" or "" (not set)."""
    if _read(name):
        return "app"
    return "windows" if value(name) else ""


def saved_at(name: str) -> datetime | None:
    saved = _read(name)
    return saved[1] if saved else None


def save(values: dict[str, str]) -> None:
    """Save every key in ``values`` (already ``cleaned``) and use it from now on."""
    for name, key in values.items():
        if name not in NAMES:
            raise KeyProblem(f"Unknown key: {name}")
        _write(name, key)
        os.environ[name] = key


def remove(names) -> None:
    """Forget keys saved in the app; ones set in Windows are used again."""
    for name in names:
        _delete(name)
        earlier = windows_value(name)
        if earlier:
            os.environ[name] = earlier
        else:
            os.environ.pop(name, None)
