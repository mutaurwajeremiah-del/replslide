"""OS credential-store backed secret storage for AI Studio provider keys."""
from __future__ import annotations

import logging
import sys
from typing import Any, Dict, Optional, Protocol, runtime_checkable

logger = logging.getLogger(__name__)
SERVICE_NAME = "ReplSlide.AIStudio"


@runtime_checkable
class SecretStore(Protocol):
    def get_secret(self, key: str) -> Optional[str]:
        ...

    def set_secret(self, key: str, value: str) -> None:
        ...

    def delete_secret(self, key: str) -> None:
        ...


class MemorySecretStore:
    """In-memory secret store for tests and ephemeral sessions."""

    def __init__(self, initial: Optional[Dict[str, str]] = None) -> None:
        self._data: Dict[str, str] = dict(initial or {})

    def get_secret(self, key: str) -> Optional[str]:
        return self._data.get(key)

    def set_secret(self, key: str, value: str) -> None:
        if value:
            self._data[key] = value
        else:
            self._data.pop(key, None)

    def delete_secret(self, key: str) -> None:
        self._data.pop(key, None)


class WindowsCredentialStore:
    """Windows Credential Manager (generic credentials) through advapi32, stdlib ctypes only.

    Secrets never touch project files, settings or logs. Entries are named
    ``ReplSlide.AIStudio:<key>`` and are visible (and removable) in Control Panel >
    Credential Manager > Windows Credentials."""

    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2
    _ERROR_NOT_FOUND = 1168

    def __init__(self, service_name: str = SERVICE_NAME, api: Any = None) -> None:
        self._service = service_name
        self._api = api if api is not None else _advapi32()

    def _target(self, key: str) -> str:
        return f"{self._service}:{key}"

    def get_secret(self, key: str) -> Optional[str]:
        try:
            return self._api.read(self._target(key))
        except OSError as exc:
            logger.debug("Credential read failed for %s: %s", key, type(exc).__name__)
            return None

    def set_secret(self, key: str, value: str) -> None:
        if not value:
            self.delete_secret(key)
            return
        self._api.write(self._target(key), value, self._CRED_PERSIST_LOCAL_MACHINE)

    def delete_secret(self, key: str) -> None:
        try:
            self._api.delete(self._target(key))
        except OSError as exc:
            logger.debug("Credential delete ignored for %s: %s", key, type(exc).__name__)


def _advapi32() -> Any:
    """Thin CredReadW / CredWriteW / CredDeleteW binding (Windows only)."""
    import ctypes
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    class CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    lib = ctypes.WinDLL("advapi32", use_last_error=True)
    PCRED = ctypes.POINTER(CREDENTIALW)
    lib.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(PCRED)]
    lib.CredReadW.restype = wintypes.BOOL
    lib.CredWriteW.argtypes = [PCRED, wintypes.DWORD]
    lib.CredWriteW.restype = wintypes.BOOL
    lib.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    lib.CredDeleteW.restype = wintypes.BOOL
    lib.CredFree.argtypes = [ctypes.c_void_p]
    lib.CredFree.restype = None
    generic = WindowsCredentialStore._CRED_TYPE_GENERIC

    class _Api:
        def read(self, target: str) -> Optional[str]:
            p = PCRED()
            if not lib.CredReadW(target, generic, 0, ctypes.byref(p)):
                err = ctypes.get_last_error()
                if err == WindowsCredentialStore._ERROR_NOT_FOUND:
                    return None
                raise ctypes.WinError(err)
            try:
                cred = p.contents
                blob = ctypes.string_at(cred.CredentialBlob, cred.CredentialBlobSize)
                return blob.decode("utf-16-le") or None
            finally:
                lib.CredFree(p)

        def write(self, target: str, value: str, persist: int) -> None:
            data = value.encode("utf-16-le")
            buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
            cred = CREDENTIALW()
            cred.Type = generic
            cred.TargetName = target
            cred.CredentialBlobSize = len(data)
            cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
            cred.Persist = persist
            cred.UserName = "ReplSlide"
            if not lib.CredWriteW(ctypes.byref(cred), 0):
                raise ctypes.WinError(ctypes.get_last_error())

        def delete(self, target: str) -> None:
            if not lib.CredDeleteW(target, generic, 0):
                err = ctypes.get_last_error()
                if err != WindowsCredentialStore._ERROR_NOT_FOUND:
                    raise ctypes.WinError(err)

    return _Api()


class KeyringSecretStore:
    """OS credential-manager secret store (Windows Credential Manager via keyring)."""

    def __init__(self, service_name: str = SERVICE_NAME) -> None:
        self._service = service_name

    def get_secret(self, key: str) -> Optional[str]:
        try:
            import keyring

            val = keyring.get_password(self._service, key)
            return val if val else None
        except Exception as exc:
            logger.debug("Keyring get_secret failed for %s: %s", key, type(exc).__name__)
            return None

    def set_secret(self, key: str, value: str) -> None:
        import keyring

        if not value:
            self.delete_secret(key)
            return
        keyring.set_password(self._service, key, value)

    def delete_secret(self, key: str) -> None:
        try:
            import keyring

            keyring.delete_password(self._service, key)
        except Exception as exc:
            logger.debug("Keyring delete_secret ignored for %s: %s", key, type(exc).__name__)


def default_secret_store() -> SecretStore:
    """The OS credential store: Windows Credential Manager on Windows (no extra package),
    the optional ``keyring`` package elsewhere, and an in-memory store (keys forgotten on
    exit, never written to disk) when neither is available."""
    if sys.platform == "win32":
        try:
            return WindowsCredentialStore()
        except (OSError, AttributeError) as exc:
            logger.warning("Windows Credential Manager unavailable (%s); API keys last for this session only.", exc)
            return MemorySecretStore()
    try:
        import keyring  # noqa: F401
    except ImportError:
        logger.warning("No OS credential store (install 'keyring'); API keys last for this session only.")
        return MemorySecretStore()
    return KeyringSecretStore()
