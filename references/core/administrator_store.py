"""Encrypted Administrator Settings store.

The file holds a PBKDF2-HMAC-SHA256 salt, an iteration count and a one-way verifier used to check the
administrator password. The data itself is sealed with AES-256-GCM using a key derived from the same
password. Only the verifier and ciphertext are written to disk. Secrets are never logged.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from pathlib import Path
from typing import Any, NamedTuple

from autohub.core import admin_crypto
from autohub.core.office_password import OFFICE_PASSWORD, OfficePassword
from autohub.core.settings import APP_DATA_DIR

ADMINISTRATOR_PATH = APP_DATA_DIR / "administrator.json"
OFFICE_FILE_PASSWORD_KEY = "office_file_password"
MIN_PASSWORD_LENGTH = 10
_GENERATED_PASSWORD_BYTES = 18
_FORMAT_VERSION = 1
_ASSOCIATED_DATA = b"autohub-administrator-settings-v1"


class AdministratorError(Exception):
    """A user-facing failure. Messages never contain passwords, keys or decrypted values."""


class _Header(NamedTuple):
    salt: bytes
    iterations: int
    verifier: bytes


class _Stored(NamedTuple):
    header: _Header
    nonce: bytes
    ciphertext: bytes


def generate_password() -> str:
    return secrets.token_urlsafe(_GENERATED_PASSWORD_BYTES)


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _unb64(value: Any) -> bytes:
    return base64.b64decode(str(value), validate=True)


def _damaged_message(path: Path) -> str:
    return (
        f"Administrator settings are damaged and cannot be read ({path}). Delete that file to set up a new "
        "administrator password; the saved Office file password will be lost."
    )


class AdministratorStore:
    def __init__(
        self,
        path: Path = ADMINISTRATOR_PATH,
        office_password: OfficePassword = OFFICE_PASSWORD,
        iterations: int = admin_crypto.KDF_ITERATIONS,
    ) -> None:
        self._path = path
        self._office_password = office_password
        self._iterations = iterations
        self._header: _Header | None = None
        self._key: bytes | None = None
        self._data: dict[str, Any] | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def configured(self) -> bool:
        return self._path.exists()

    @property
    def unlocked(self) -> bool:
        return self._data is not None

    def check(self) -> None:
        """Raise AdministratorError when the stored file exists but cannot be parsed. No password needed."""
        self._read()

    def setup(self, password: str) -> None:
        """Create the store with `password` and unlock it. Refuses to overwrite an existing store."""
        if self.configured:
            raise AdministratorError("The administrator password is already set.")
        self._validate_new(password)
        header, key = self._new_header(password)
        self._save(header, key, {})

    def verify(self, password: str) -> bool:
        """True when `password` matches the stored administrator password. Changes no state."""
        return self._open(password) is not None

    def unlock(self, password: str) -> bool:
        """Check `password` and load the encrypted data into memory. False when the password is wrong."""
        opened = self._open(password)
        if opened is None:
            return False
        header, key, data = opened
        self._header, self._key, self._data = header, key, data
        self._sync_office_password()
        return True

    def lock(self) -> None:
        self._header = None
        self._key = None
        self._data = None
        self._office_password.clear()

    def change_password(self, current: str, new: str) -> bool:
        """Re-seal the data under `new`. False when `current` is wrong; raises when not unlocked or too short."""
        self._require_unlocked()
        if not self.verify(current):
            return False
        self._validate_new(new)
        header, key = self._new_header(new)
        self._save(header, key, self._data)
        return True

    def office_file_password(self) -> str:
        self._require_unlocked()
        return self._data.get(OFFICE_FILE_PASSWORD_KEY, "")

    def set_office_file_password(self, password: str) -> None:
        """Store the Office file password inside the encrypted file; an empty string removes it."""
        self._require_unlocked()
        data = dict(self._data)
        if password:
            data[OFFICE_FILE_PASSWORD_KEY] = password
        else:
            data.pop(OFFICE_FILE_PASSWORD_KEY, None)
        self._save(self._header, self._key, data)

    def _require_unlocked(self) -> None:
        if not self.unlocked:
            raise AdministratorError("Unlock the Administrator tab first.")

    def _validate_new(self, password: str) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise AdministratorError(f"Use at least {MIN_PASSWORD_LENGTH} characters.")

    def _new_header(self, password: str) -> tuple[_Header, bytes]:
        salt = admin_crypto.new_salt()
        authentication_key, key = admin_crypto.derive_keys(password, salt, self._iterations)
        return _Header(salt, self._iterations, admin_crypto.verifier_of(authentication_key)), key

    def _open(self, password: str) -> tuple[_Header, bytes, dict[str, Any]] | None:
        stored = self._read()
        if stored is None:
            return None
        header = stored.header
        authentication_key, key = admin_crypto.derive_keys(password, header.salt, header.iterations)
        if not hmac.compare_digest(admin_crypto.verifier_of(authentication_key), header.verifier):
            return None
        try:
            plaintext = admin_crypto.decrypt(key, stored.nonce, stored.ciphertext, _ASSOCIATED_DATA)
            data = json.loads(plaintext.decode("utf-8"))
        except (admin_crypto.DecryptionError, ValueError):
            raise AdministratorError(_damaged_message(self._path)) from None
        if not isinstance(data, dict):
            raise AdministratorError(_damaged_message(self._path))
        return header, key, data

    def _read(self) -> _Stored | None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as error:
            raise AdministratorError(f"Could not read administrator settings: {error.strerror or error}") from None
        try:
            fields = json.loads(raw)
            if fields["version"] != _FORMAT_VERSION:
                raise ValueError("unsupported version")
            iterations = int(fields["iterations"])
            if iterations < admin_crypto.MIN_KDF_ITERATIONS:
                raise ValueError("iteration count too low")
            return _Stored(
                header=_Header(_unb64(fields["salt"]), iterations, _unb64(fields["verifier"])),
                nonce=_unb64(fields["nonce"]),
                ciphertext=_unb64(fields["ciphertext"]),
            )
        except (ValueError, KeyError, TypeError) as error:
            raise AdministratorError(_damaged_message(self._path)) from error

    def _save(self, header: _Header, key: bytes, data: dict[str, Any]) -> None:
        nonce, ciphertext = admin_crypto.encrypt(key, json.dumps(data).encode("utf-8"), _ASSOCIATED_DATA)
        fields = {
            "version": _FORMAT_VERSION,
            "kdf": "PBKDF2-HMAC-SHA256",
            "iterations": header.iterations,
            "salt": _b64(header.salt),
            "verifier": _b64(header.verifier),
            "cipher": "AES-256-GCM",
            "nonce": _b64(nonce),
            "ciphertext": _b64(ciphertext),
        }
        temporary = self._path.with_suffix(".tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(fields, indent=2), encoding="utf-8")
            temporary.replace(self._path)
        except OSError as error:
            raise AdministratorError(f"Could not save administrator settings: {error.strerror or error}") from None
        self._header, self._key, self._data = header, key, data
        self._sync_office_password()

    def _sync_office_password(self) -> None:
        if self._data and self._data.get(OFFICE_FILE_PASSWORD_KEY):
            self._office_password.set_password(self._data[OFFICE_FILE_PASSWORD_KEY])
        else:
            self._office_password.clear()


ADMINISTRATOR = AdministratorStore()
