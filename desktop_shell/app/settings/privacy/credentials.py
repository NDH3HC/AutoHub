"""Builds the Excel password credential store from the platform backend and the existing QSettings."""

from __future__ import annotations

from PySide6.QtCore import QSettings

from app.core.security.credential_backends import PPTX_ORDER_KEY, QSettingsOrderStore, WindowsCredentialBackend
from app.core.security.credential_store import PPTX_TARGET_PREFIX, ExcelPasswordCredentialStore


def build_excel_password_store(settings: QSettings | None = None) -> ExcelPasswordCredentialStore:
    """Raises CredentialStoreError when Windows Credential Manager support is unavailable."""
    backend = WindowsCredentialBackend()
    return ExcelPasswordCredentialStore(backend, QSettingsOrderStore(settings or QSettings()))


def build_powerpoint_password_store(settings: QSettings | None = None) -> ExcelPasswordCredentialStore:
    """PowerPoint passwords: own Credential Manager namespace and own order list; never shared with Excel."""
    backend = WindowsCredentialBackend()
    order = QSettingsOrderStore(settings or QSettings(), order_key=PPTX_ORDER_KEY)
    return ExcelPasswordCredentialStore(backend, order, target_prefix=PPTX_TARGET_PREFIX)
