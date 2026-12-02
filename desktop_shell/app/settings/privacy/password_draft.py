"""Reconcile an edited password draft with the credential store. Qt-free; the dialog only edits the draft."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.security.credential_store import ExcelPasswordCredentialStore


@dataclass(slots=True)
class DraftRow:
    """One editable row. `credential_id` is None for a row not yet saved."""

    credential_id: str | None
    text: str = field(repr=False)


def load_draft(store: ExcelPasswordCredentialStore) -> list[DraftRow]:
    """Read saved passwords into a draft, in stored order, masked later by the dialog."""
    rows: list[DraftRow] = []
    for credential_id in store.list_excel_passwords():
        rows.append(DraftRow(credential_id, store.read_excel_password(credential_id) or ""))
    return rows


def commit_draft(store: ExcelPasswordCredentialStore, rows: list[DraftRow]) -> None:
    """Make the store match the draft: remove deleted rows, update changed ones, add new ones, then reorder.

    Callers must validate the draft first; this function assumes every text is non-empty and unique.
    """
    kept_ids = {row.credential_id for row in rows if row.credential_id is not None}
    for credential_id in store.list_excel_passwords():
        if credential_id not in kept_ids:
            store.remove_excel_password(credential_id)

    final_ids: list[str] = []
    for row in rows:
        if row.credential_id is None:
            final_ids.append(store.add_excel_password(row.text))
            continue
        if store.read_excel_password(row.credential_id) != row.text:
            store.update_excel_password(row.credential_id, row.text)
        final_ids.append(row.credential_id)

    if store.list_excel_passwords() != final_ids:
        store.reorder_excel_passwords(final_ids)
