"""Credential store and password provider: persistence, order, duplicates, and redaction. No real credentials used."""

from __future__ import annotations

import logging

import pytest

from app.core.security.credential_store import (
    TARGET_PREFIX,
    CredentialStoreError,
    ExcelPasswordCredentialStore,
)
from app.core.security.excel_password_provider import (
    ConfiguredPasswordProvider,
    NoPasswordProvider,
    build_candidates,
    unique_in_order,
)


class MemoryBackend:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}
        self.writes = 0

    def write(self, target: str, secret: str) -> None:
        self.writes += 1
        self.data[target] = secret

    def read(self, target: str) -> str | None:
        return self.data.get(target)

    def delete(self, target: str) -> None:
        self.data.pop(target, None)


class MemoryOrder:
    def __init__(self, fail_on_save: bool = False) -> None:
        self.ids: list[str] = []
        self.fail_on_save = fail_on_save

    def load_ids(self) -> list[str]:
        return list(self.ids)

    def save_ids(self, ids) -> None:  # noqa: ANN001
        if self.fail_on_save:
            raise OSError("settings unavailable")
        self.ids = list(ids)


@pytest.fixture
def backend() -> MemoryBackend:
    return MemoryBackend()


@pytest.fixture
def order() -> MemoryOrder:
    return MemoryOrder()


@pytest.fixture
def store(backend, order) -> ExcelPasswordCredentialStore:
    return ExcelPasswordCredentialStore(backend, order)


# --- persistence and order -------------------------------------------------

def test_add_appends_in_creation_order_and_keeps_user_order(store) -> None:
    first = store.add_excel_password("alpha-secret")
    second = store.add_excel_password("bravo-secret")
    assert store.list_excel_passwords() == [first, second]


def test_reorder_persists_exact_user_order(store, order) -> None:
    a = store.add_excel_password("one-value")
    b = store.add_excel_password("two-value")
    c = store.add_excel_password("three-value")
    store.reorder_excel_passwords([c, a, b])
    assert order.ids == [c, a, b]
    assert store.list_excel_passwords() == [c, a, b]


def test_reorder_rejects_ids_that_do_not_match_stored_entries(store) -> None:
    a = store.add_excel_password("one-value")
    store.add_excel_password("two-value")
    with pytest.raises(CredentialStoreError):
        store.reorder_excel_passwords([a])
    with pytest.raises(CredentialStoreError):
        store.reorder_excel_passwords([a, a])


def test_update_replaces_value_without_changing_position(store, backend) -> None:
    a = store.add_excel_password("old-value")
    b = store.add_excel_password("other-value")
    store.update_excel_password(a, "new-value")
    assert store.list_excel_passwords() == [a, b]
    assert store.read_excel_password(a) == "new-value"


def test_remove_deletes_secret_and_keeps_others_in_order(store, backend) -> None:
    a = store.add_excel_password("one-value")
    b = store.add_excel_password("two-value")
    c = store.add_excel_password("three-value")
    store.remove_excel_password(b)
    assert store.list_excel_passwords() == [a, c]
    assert f"{TARGET_PREFIX}{b}" not in backend.data
    with pytest.raises(CredentialStoreError):
        store.read_excel_password(b)


def test_clear_removes_every_entry(store, backend) -> None:
    store.add_excel_password("one-value")
    store.add_excel_password("two-value")
    store.clear_excel_passwords()
    assert store.list_excel_passwords() == []
    assert backend.data == {}
    assert store.has_excel_passwords() is False


def test_credential_ids_are_opaque_and_unique(store) -> None:
    ids = {store.add_excel_password(f"secret-{n:03d}") for n in range(20)}
    assert len(ids) == 20
    assert all(i.isalnum() and len(i) == 32 for i in ids)


def test_each_password_is_its_own_credential_entry(store, backend) -> None:
    store.add_excel_password("one-value")
    store.add_excel_password("two-value")
    assert len(backend.data) == 2
    assert all(key.startswith(TARGET_PREFIX) for key in backend.data)


# --- validation ---------------------------------------------------------

def test_empty_password_is_rejected(store) -> None:
    with pytest.raises(CredentialStoreError, match="cannot be empty"):
        store.add_excel_password("")


def test_non_text_password_is_rejected(store) -> None:
    with pytest.raises(CredentialStoreError):
        store.add_excel_password(12345)  # type: ignore[arg-type]


def test_unknown_id_is_rejected_without_touching_backend(store, backend) -> None:
    store.add_excel_password("one-value")
    writes_before = backend.writes
    with pytest.raises(CredentialStoreError):
        store.update_excel_password("0" * 32, "x-value")
    assert backend.writes == writes_before


def test_invalid_id_characters_are_rejected(store) -> None:
    store.add_excel_password("one-value")
    with pytest.raises(CredentialStoreError):
        store.read_excel_password("../../evil")


def test_add_rolls_back_secret_when_order_save_fails(backend) -> None:
    failing = ExcelPasswordCredentialStore(backend, MemoryOrder(fail_on_save=True))
    with pytest.raises(OSError):
        failing.add_excel_password("orphan-check")
    assert backend.data == {}, "a secret must not stay behind without an order entry"


# --- provider: ordered candidates, dedupe, and no silent skipping -----------

def test_provider_yields_configured_order(store) -> None:
    a = store.add_excel_password("first-pw")
    b = store.add_excel_password("second-pw")
    store.reorder_excel_passwords([b, a])
    provider = ConfiguredPasswordProvider(store)
    assert provider.get_password_candidates() == ("second-pw", "first-pw")


def test_provider_fails_loudly_on_unreadable_entry(store, backend) -> None:
    a = store.add_excel_password("first-pw")
    store.add_excel_password("second-pw")
    backend.data.pop(f"{TARGET_PREFIX}{a}")
    with pytest.raises(CredentialStoreError):
        ConfiguredPasswordProvider(store).get_password_candidates()


def test_no_password_provider_yields_nothing() -> None:
    assert NoPasswordProvider().get_password_candidates() == ()


def test_explicit_password_is_placed_first_and_deduplicated(store) -> None:
    store.add_excel_password("shared-pw")
    store.add_excel_password("other-pw")
    candidates = build_candidates("shared-pw", ConfiguredPasswordProvider(store))
    assert candidates == ("shared-pw", "other-pw")


def test_unique_in_order_keeps_first_occurrence() -> None:
    assert list(unique_in_order(["a", "b", "a", "c", "b"])) == ["a", "b", "c"]


# --- secret redaction: nothing secret reaches logs or reprs --------------

def test_store_never_logs_password_values(store, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    store.add_excel_password("unique-secret-marker-5150")
    store.list_excel_passwords()
    assert "unique-secret-marker-5150" not in caplog.text


def test_credential_error_message_never_contains_submitted_value() -> None:
    store = ExcelPasswordCredentialStore(MemoryBackend(), MemoryOrder())
    store.add_excel_password("kept-value")
    with pytest.raises(CredentialStoreError) as info:
        store.reorder_excel_passwords(["not-a-real-id"])
    assert "kept-value" not in str(info.value)
    assert "not-a-real-id" not in str(info.value)
