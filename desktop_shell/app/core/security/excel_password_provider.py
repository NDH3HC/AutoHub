"""Ordered password candidates for protected Excel workbooks. Passwords are never logged or persisted here."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Protocol

from app.core.security.credential_store import CredentialStoreError, ExcelPasswordCredentialStore


class ExcelPasswordProvider(Protocol):
    def get_password_candidates(self) -> tuple[str, ...]: ...


class ConfiguredPasswordProvider:
    """Yields saved passwords in the user-defined order; an unreadable entry is an error, not skipped."""

    def __init__(self, store: ExcelPasswordCredentialStore) -> None:
        self._store = store

    def get_password_candidates(self) -> tuple[str, ...]:
        candidates: list[str] = []
        for credential_id in self._store.list_excel_passwords():
            secret = self._store.read_excel_password(credential_id)
            if not secret:
                raise CredentialStoreError("A saved workbook password could not be read.")
            candidates.append(secret)
        return tuple(unique_in_order(candidates))


class NoPasswordProvider:
    def get_password_candidates(self) -> tuple[str, ...]:
        return ()


def build_candidates(explicit: str | None, provider: ExcelPasswordProvider) -> tuple[str, ...]:
    """Explicit operation password first, then configured passwords; duplicates removed, order kept."""
    ordered: list[str] = []
    if explicit:
        ordered.append(explicit)
    ordered.extend(provider.get_password_candidates())
    return tuple(unique_in_order(ordered))


def unique_in_order(values: Iterable[str]) -> Iterator[str]:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        yield value
