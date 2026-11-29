"""Platform edges for the credential store: Windows Credential Manager and QSettings order storage."""

from __future__ import annotations

from collections.abc import Sequence

from app.core.security.credential_store import CredentialStoreError

_ORDER_KEY = "privacy/excel_password_ids"
_CONFIGURED_KEY = "privacy/excel_passwords_configured"
PPTX_ORDER_KEY = "privacy/pptx_password_ids"


class WindowsCredentialBackend:
    """Stores each secret as a generic credential. Windows keeps text blobs as UTF-16LE and returns raw bytes."""

    def __init__(self) -> None:
        try:
            import win32cred
        except ImportError as error:
            raise CredentialStoreError("Windows Credential Manager requires pywin32.") from error
        self._cred = win32cred

    def write(self, target: str, secret: str) -> None:
        try:
            self._cred.CredWrite(
                {
                    "Type": self._cred.CRED_TYPE_GENERIC,
                    "TargetName": target,
                    "UserName": "AutoHub",
                    "CredentialBlob": secret,
                    "Persist": self._cred.CRED_PERSIST_LOCAL_MACHINE,
                },
                0,
            )
        except Exception as error:  # noqa: BLE001 - never expose target or secret in the message
            raise CredentialStoreError("The password could not be saved to Windows Credential Manager.") from error

    def read(self, target: str) -> str | None:
        try:
            entry = self._cred.CredRead(target, self._cred.CRED_TYPE_GENERIC)
        except Exception as error:  # noqa: BLE001
            if getattr(error, "winerror", None) == 1168:
                return None
            raise CredentialStoreError("The password could not be read from Windows Credential Manager.") from error
        blob = bytes(entry.get("CredentialBlob") or b"")
        return blob.decode("utf-16-le")

    def delete(self, target: str) -> None:
        try:
            self._cred.CredDelete(target, self._cred.CRED_TYPE_GENERIC, 0)
        except Exception as error:  # noqa: BLE001
            if getattr(error, "winerror", None) == 1168:
                return
            raise CredentialStoreError("The password could not be removed from Windows Credential Manager.") from error


class QSettingsOrderStore:
    """Holds ordered opaque IDs and a configured flag only. It never receives a password."""

    def __init__(self, settings: object, order_key: str = _ORDER_KEY) -> None:
        self._settings = settings
        self._order_key = order_key
        self._configured_key = f"{order_key}_configured" if order_key != _ORDER_KEY else _CONFIGURED_KEY

    def load_ids(self) -> list[str]:
        value = self._settings.value(self._order_key, [])  # type: ignore[attr-defined]
        if isinstance(value, str):
            value = [value] if value else []
        return [str(item) for item in (value or [])]

    def save_ids(self, ids: Sequence[str]) -> None:
        self._settings.setValue(self._order_key, list(ids))  # type: ignore[attr-defined]
        self._settings.setValue(self._configured_key, bool(ids))  # type: ignore[attr-defined]
