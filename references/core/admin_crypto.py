"""Key derivation and AES-256-GCM helpers for Administrator Settings.

Pure functions only: no file, UI or logging access. Secrets passed in are never returned in error messages.
"""

from __future__ import annotations

import hashlib
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KDF_ITERATIONS = 600_000
MIN_KDF_ITERATIONS = 1_000
_SALT_BYTES = 16
_NONCE_BYTES = 12
_HALF_BYTES = 32


class DecryptionError(Exception):
    """The ciphertext failed authentication: wrong key or damaged data."""


def new_salt() -> bytes:
    return secrets.token_bytes(_SALT_BYTES)


def derive_keys(password: str, salt: bytes, iterations: int) -> tuple[bytes, bytes]:
    """Split one PBKDF2-HMAC-SHA256 output into an authentication input and an independent AES-256 key."""
    material = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, dklen=2 * _HALF_BYTES
    )
    return material[:_HALF_BYTES], material[_HALF_BYTES:]


def verifier_of(authentication_key: bytes) -> bytes:
    """One-way value stored to check passwords; it cannot be used to recover the AES key."""
    return hashlib.sha256(b"autohub-administrator-verifier\x00" + authentication_key).digest()


def encrypt(key: bytes, plaintext: bytes, associated_data: bytes) -> tuple[bytes, bytes]:
    """Return (nonce, ciphertext) using a fresh random nonce."""
    nonce = os.urandom(_NONCE_BYTES)
    return nonce, AESGCM(key).encrypt(nonce, plaintext, associated_data)


def decrypt(key: bytes, nonce: bytes, ciphertext: bytes, associated_data: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, associated_data)
    except InvalidTag as error:
        raise DecryptionError("authentication failed") from error
