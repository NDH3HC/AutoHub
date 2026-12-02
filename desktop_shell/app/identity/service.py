"""Identity source for the account controller. Never raises: every failure becomes a warning and a fallback identity.

Logs carry only event names and warning codes. Identity values never reach the log.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from typing import Protocol

from app.identity.models import (
    CurrentUserIdentity,
    DirectoryAttributes,
    IdentityLookupError,
    IdentityWarning,
    WindowsAccount,
)
from app.identity.resolver import resolve_identity
from app.identity.windows_account import read_local_account, read_windows_account

logger = logging.getLogger("autohub.identity")


class DirectoryReader(Protocol):
    def read_current_user(self) -> DirectoryAttributes: ...

    def read_thumbnail(self, distinguished_name: str) -> bytes | None: ...


class CurrentUserIdentitySource(Protocol):
    def local_identity(self, warnings: Iterable[IdentityWarning] = ()) -> CurrentUserIdentity: ...

    def lookup(self) -> CurrentUserIdentity: ...

    def thumbnail(self, identity: CurrentUserIdentity) -> bytes | None: ...


class WindowsCurrentUserIdentityService:
    def __init__(
        self,
        directory: DirectoryReader,
        *,
        local_account: Callable[[], WindowsAccount] = read_local_account,
        windows_account: Callable[[], WindowsAccount] = read_windows_account,
    ) -> None:
        self._directory = directory
        self._local_account = local_account
        self._windows_account = windows_account

    def local_identity(self, warnings: Iterable[IdentityWarning] = ()) -> CurrentUserIdentity:
        """Environment-only identity; no directory call, safe on the UI thread."""
        return resolve_identity(self._local_account(), None, tuple(warnings))

    def lookup(self) -> CurrentUserIdentity:
        """Blocking lookup for a worker thread. Returns a fallback identity instead of raising."""
        account = self._windows_account()
        if account.is_local:
            return resolve_identity(account, None, (IdentityWarning.LOCAL_ACCOUNT,))

        try:
            directory = self._directory.read_current_user()
        except IdentityLookupError as error:
            warning = error.warning
        except TimeoutError:
            warning = IdentityWarning.DIRECTORY_TIMEOUT
        except Exception as error:  # noqa: BLE001 - any directory failure degrades to the Windows-only view
            logger.info("identity.directory_failed error=%s", type(error).__name__)
            warning = IdentityWarning.DIRECTORY_UNAVAILABLE
        else:
            logger.info("identity.loaded source=active_directory")
            return resolve_identity(account, directory, ())

        logger.info("identity.fallback warning=%s", warning.value)
        return resolve_identity(account, None, (warning,))

    def thumbnail(self, identity: CurrentUserIdentity) -> bytes | None:
        if not identity.distinguished_name:
            return None
        try:
            return self._directory.read_thumbnail(identity.distinguished_name)
        except Exception as error:  # noqa: BLE001 - a missing photo is never an error for the user
            logger.info("identity.photo_failed error=%s", type(error).__name__)
            return None
