"""OS credential-store backed secret storage for AI Studio provider keys."""
from __future__ import annotations

import logging
from typing import Dict, Optional, Protocol, runtime_checkable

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
