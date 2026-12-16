"""Optional provider credentials, stored in the operating system keychain via keyring.

Secrets are never written to the database, settings files, logs or API responses.
"""

from __future__ import annotations

import contextlib
from typing import Protocol

import keyring
import keyring.errors

KEYRING_SERVICE = "ProspectAI"


class SecretStoreUnavailableError(RuntimeError):
    """No usable OS keychain. ProspectAI refuses to fall back to plain-text storage."""


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class KeyringSecretStore:
    def __init__(self, service: str = KEYRING_SERVICE) -> None:
        self.service = service

    def _check_backend(self) -> None:
        backend = keyring.get_keyring()
        if getattr(backend, "priority", 0) <= 0 or "fail" in type(backend).__module__:
            raise SecretStoreUnavailableError(
                "No secure OS keychain is available. Install or unlock a keyring backend "
                "(Windows Credential Manager, macOS Keychain or Secret Service on Linux)."
            )

    def get(self, name: str) -> str | None:
        self._check_backend()
        return keyring.get_password(self.service, name)

    def set(self, name: str, value: str) -> None:
        self._check_backend()
        try:
            keyring.set_password(self.service, name, value)
        except keyring.errors.KeyringError as exc:
            raise SecretStoreUnavailableError("The OS keychain rejected the secret.") from exc

    def delete(self, name: str) -> None:
        self._check_backend()
        with contextlib.suppress(keyring.errors.PasswordDeleteError):
            keyring.delete_password(self.service, name)


class MemorySecretStore:
    """In-memory store for tests and demos."""

    def __init__(self) -> None:
        self._values: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self._values.get(name)

    def set(self, name: str, value: str) -> None:
        self._values[name] = value

    def delete(self, name: str) -> None:
        self._values.pop(name, None)


def provider_secret_name(provider_id: str, field_name: str = "api_key") -> str:
    """Keychain entry for one credential of a source in services/sources/registry.py."""
    from prospectai.services.sources.registry import SOURCES

    info = SOURCES.get(provider_id)
    if info is None or field_name not in {c.name for c in info.credentials}:
        raise KeyError(f"{provider_id}/{field_name}")
    return f"provider/{provider_id}/{field_name}"
