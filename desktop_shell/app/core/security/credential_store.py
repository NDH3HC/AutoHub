"""Ordered Excel workbook passwords stored one-per-entry in the OS credential store.

Secrets are written only to the backend (Windows Credential Manager in production). The ordered list of opaque
IDs is kept in a separate order store, which never sees a password value.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Protocol

TARGET_PREFIX = "AutoHub/ExcelHandler/WorkbookPassword/"
PPTX_TARGET_PREFIX = "AutoHub/PptxHandler/PresentationPassword/"
MAX_PASSWORD_LENGTH = 1024


class CredentialStoreError(Exception):
    """Sanitized failure; the message never includes a password, length, or target name."""


class CredentialBackend(Protocol):
    def write(self, target: str, secret: str) -> None: ...

    def read(self, target: str) -> str | None: ...

    def delete(self, target: str) -> None: ...


class OrderStore(Protocol):
    def load_ids(self) -> list[str]: ...

    def save_ids(self, ids: Sequence[str]) -> None: ...


class ExcelPasswordCredentialStore:
    """CRUD and ordering for workbook passwords. Order is user-defined and never sorted."""

    def __init__(self, backend: CredentialBackend, order: OrderStore, target_prefix: str = TARGET_PREFIX) -> None:
        self._backend = backend
        self._order = order
        self._prefix = target_prefix

    def list_excel_passwords(self) -> list[str]:
        """Return the ordered credential IDs. Passwords are read only by `read_excel_password`."""
        return list(self._order.load_ids())

    def read_excel_password(self, credential_id: str) -> str | None:
        """Return the password for one ID, or None if the entry is missing."""
        self._require_known(credential_id)
        return self._backend.read(_target(credential_id, self._prefix))

    def add_excel_password(self, password: str) -> str:
        """Store a new password at the end of the order and return its opaque ID."""
        _validate_secret(password)
        credential_id = uuid.uuid4().hex
        self._backend.write(_target(credential_id, self._prefix), password)
        try:
            self._order.save_ids([*self._order.load_ids(), credential_id])
        except Exception:
            self._backend.delete(_target(credential_id, self._prefix))
            raise
        return credential_id

    def update_excel_password(self, credential_id: str, password: str) -> None:
        self._require_known(credential_id)
        _validate_secret(password)
        self._backend.write(_target(credential_id, self._prefix), password)

    def remove_excel_password(self, credential_id: str) -> None:
        self._require_known(credential_id)
        self._order.save_ids([item for item in self._order.load_ids() if item != credential_id])
        self._backend.delete(_target(credential_id, self._prefix))

    def reorder_excel_passwords(self, ids: Sequence[str]) -> None:
        """Persist the exact order given; it must be a permutation of the stored IDs."""
        current = self._order.load_ids()
        if sorted(ids) != sorted(current) or len(set(ids)) != len(ids):
            raise CredentialStoreError("Password order does not match the stored entries.")
        self._order.save_ids(list(ids))

    def clear_excel_passwords(self) -> None:
        ids = self._order.load_ids()
        self._order.save_ids([])
        for credential_id in ids:
            self._backend.delete(_target(credential_id, self._prefix))

    def has_excel_passwords(self) -> bool:
        return bool(self._order.load_ids())

    def _require_known(self, credential_id: str) -> None:
        if credential_id not in self._order.load_ids():
            raise CredentialStoreError("Password entry was not found.")


def _target(credential_id: str, prefix: str = TARGET_PREFIX) -> str:
    if not credential_id or not credential_id.isalnum():
        raise CredentialStoreError("Invalid password entry identifier.")
    return f"{prefix}{credential_id}"


def _validate_secret(password: str) -> None:
    if not isinstance(password, str):
        raise CredentialStoreError("Password must be text.")
    if not password:
        raise CredentialStoreError("Password cannot be empty.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise CredentialStoreError("Password is too long.")
