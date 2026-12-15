"""Optional provider credentials, stored in the operating system keychain via keyring.

Secrets are never written to the database, settings files, logs or API responses.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Protocol

import keyring
import keyring.errors

KEYRING_SERVICE = "ProspectAI"


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    name: str
    purpose: str
    website: str


# Optional integrations. Each one is disabled by default and is only implemented in
# Phase 3, after its current official API documentation and free quota have been checked.
PROVIDERS: dict[str, ProviderInfo] = {
    p.id: p
    for p in (
        ProviderInfo("hunter", "Hunter", "Email lookup and verification", "https://hunter.io"),
        ProviderInfo("prospeo", "Prospeo", "Professional email finder", "https://prospeo.io"),
        ProviderInfo(
            "verifalia", "Verifalia", "Email address verification", "https://verifalia.com"
        ),
        ProviderInfo(
            "companies_house",
            "Companies House",
            "UK company registry (free key)",
            "https://developer.company-information.service.gov.uk",
        ),
    )
}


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


def provider_secret_name(provider_id: str) -> str:
    if provider_id not in PROVIDERS:
        raise KeyError(provider_id)
    return f"provider/{provider_id}/api_key"
