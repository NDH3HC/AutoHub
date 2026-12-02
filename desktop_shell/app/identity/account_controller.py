"""Session-scoped account state: shows the Windows fallback at once, then one background lookup, then an optional photo.

Rules:
- One lookup per session. A failure or timeout is not retried automatically.
- The identity and photo are held in memory only. Nothing is written to disk or QSettings.
- Each stage is bounded by a timer on the UI thread. A late result from an invalidated job is dropped by the runner.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from app.identity.models import CurrentUserIdentity, IdentityWarning
from app.identity.service import CurrentUserIdentitySource
from app.identity.view_model import AccountView, build_account_view
from app.jobs.office_job import OfficeJobRunner

LOOKUP_TIMEOUT_MS = 15_000
PHOTO_TIMEOUT_MS = 10_000
_STAGE_LOOKUP = "lookup"
_STAGE_PHOTO = "photo"
_UNAVAILABLE_VIEW = AccountView(
    display_name="Windows account",
    initials="",
    mail=None,
    account=None,
    organization=None,
    notice=None,
)


class AccountController(QObject):
    viewChanged = Signal(object)
    avatarChanged = Signal(object)

    def __init__(
        self,
        source: CurrentUserIdentitySource | None,
        parent: QObject | None = None,
        *,
        lookup_timeout_ms: int = LOOKUP_TIMEOUT_MS,
        photo_timeout_ms: int = PHOTO_TIMEOUT_MS,
    ) -> None:
        super().__init__(parent)
        self._source = source
        self._started = False
        self._identity: CurrentUserIdentity | None = None
        self._view = _UNAVAILABLE_VIEW if source is None else build_account_view(source.local_identity())
        self._lookup_timeout_ms = lookup_timeout_ms
        self._photo_timeout_ms = photo_timeout_ms
        self._timer_stage: str | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self._lookup_runner = OfficeJobRunner(self)
        self._photo_runner = OfficeJobRunner(self)
        self._lookup_runner.succeeded.connect(self._on_lookup_succeeded)
        self._lookup_runner.failed.connect(self._on_lookup_failed)
        self._photo_runner.succeeded.connect(self._on_photo_succeeded)
        self._photo_runner.failed.connect(self._on_photo_failed)

    @property
    def view(self) -> AccountView:
        return self._view

    @property
    def identity(self) -> CurrentUserIdentity | None:
        return self._identity

    def start(self) -> None:
        """Starts the single lookup for this session. Later calls do nothing."""
        if self._started or self._source is None:
            return
        self._started = True
        source = self._source
        started = self._lookup_runner.start(
            lambda _context: source.lookup(),
            stage="Reading account",
            failure_message="Account details could not be read.",
            requires_com=True,
        )
        if started:
            self._arm_timer(_STAGE_LOOKUP, self._lookup_timeout_ms)

    def _on_lookup_succeeded(self, result: object) -> None:
        self._stop_timer(_STAGE_LOOKUP)
        if not isinstance(result, CurrentUserIdentity):
            self._apply_fallback(IdentityWarning.DIRECTORY_UNAVAILABLE)
            return
        self._identity = result
        self._view = build_account_view(result)
        self.viewChanged.emit(self._view)
        self._start_photo(result)

    def _on_lookup_failed(self, _error: object) -> None:
        self._stop_timer(_STAGE_LOOKUP)
        self._apply_fallback(IdentityWarning.DIRECTORY_UNAVAILABLE)

    def _on_timeout(self) -> None:
        stage, self._timer_stage = self._timer_stage, None
        if stage == _STAGE_LOOKUP:
            self._lookup_runner.invalidate()
            self._apply_fallback(IdentityWarning.DIRECTORY_TIMEOUT)
        elif stage == _STAGE_PHOTO:
            self._photo_runner.invalidate()

    def _start_photo(self, identity: CurrentUserIdentity) -> None:
        if not identity.distinguished_name or self._source is None:
            return
        source = self._source

        def load(_context: object) -> QImage | None:
            return _decode_photo(source.thumbnail(identity))

        started = self._photo_runner.start(
            load,
            stage="Reading photo",
            failure_message="Photo could not be read.",
            requires_com=True,
        )
        if started:
            self._arm_timer(_STAGE_PHOTO, self._photo_timeout_ms)

    def _on_photo_succeeded(self, image: object) -> None:
        self._stop_timer(_STAGE_PHOTO)
        if isinstance(image, QImage) and not image.isNull():
            self.avatarChanged.emit(image)

    def _on_photo_failed(self, _error: object) -> None:
        self._stop_timer(_STAGE_PHOTO)

    def _apply_fallback(self, warning: IdentityWarning) -> None:
        if self._source is None:
            return
        self._identity = None
        self._view = build_account_view(self._source.local_identity((warning,)))
        self.viewChanged.emit(self._view)

    def _arm_timer(self, stage: str, timeout_ms: int) -> None:
        self._timer_stage = stage
        self._timer.start(timeout_ms)

    def _stop_timer(self, stage: str) -> None:
        if self._timer_stage == stage:
            self._timer.stop()
            self._timer_stage = None


def _decode_photo(data: bytes | None) -> QImage | None:
    if not data:
        return None
    image = QImage.fromData(data)
    return None if image.isNull() else image
