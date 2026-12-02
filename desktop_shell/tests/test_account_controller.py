"""Account controller: local view first, one background lookup per session, bounded stages, late results dropped.

No real directory is contacted. The source is a fake whose blocking behavior is controlled by threading.Event with bounded waits.
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QBuffer, QCoreApplication, QEventLoop, QIODevice, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from app.identity.account_controller import AccountController
from app.identity.models import DirectoryAttributes, IdentitySource, IdentityWarning, WindowsAccount
from app.identity.resolver import resolve_identity
from app.jobs.office_job import shutdown_office_jobs

_WAIT_MS = 10_000
LOCAL = WindowsAccount(username="builder", domain="PC-01", is_local=True)
DOMAIN = WindowsAccount(username="jdoe", domain="CORP", is_local=False, display_name="Jane Doe")
DIRECTORY_ATTRIBUTES = DirectoryAttributes(
    display_name="Jane Doe",
    mail="jane.doe@example.com",
    sam_account_name="jdoe",
    company="Example Auto",
    distinguished_name="CN=Jane Doe,DC=corp,DC=example,DC=com",
)


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture(autouse=True)
def _drain_jobs(qapp):
    yield
    shutdown_office_jobs(_WAIT_MS)


def _pump_until(qapp, predicate, timeout_ms: int = _WAIT_MS) -> bool:  # noqa: ANN001
    """Processes queued Qt events until predicate() is true or the deadline passes. Never blocks the UI thread."""
    loop = QEventLoop()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    deadline.start(timeout_ms)
    ticker = QTimer()
    ticker.setInterval(5)

    def check() -> None:
        if predicate():
            loop.quit()

    ticker.timeout.connect(check)
    ticker.start()
    try:
        loop.exec()
    finally:
        ticker.stop()
        deadline.stop()
    return predicate()


def _png_bytes() -> bytes:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class FakeSource:
    """Fake identity source. Records calls. Never touches Windows, ADSI, or COM."""

    def __init__(self, *, lookup=None, thumbnail=None, attributes: DirectoryAttributes | None = DIRECTORY_ATTRIBUTES):
        self._lookup = lookup
        self._thumbnail = thumbnail
        self._attributes = attributes
        self.lookup_calls = 0
        self.thumbnail_calls: list[str] = []
        self.local_calls: list[tuple[IdentityWarning, ...]] = []

    def local_identity(self, warnings=()):  # noqa: ANN001
        self.local_calls.append(tuple(warnings))
        return resolve_identity(LOCAL, None, tuple(warnings))

    def lookup(self):  # noqa: ANN201
        self.lookup_calls += 1
        if self._lookup is not None:
            return self._lookup()
        return resolve_identity(DOMAIN, self._attributes, ())

    def thumbnail(self, identity):  # noqa: ANN001, ANN201
        self.thumbnail_calls.append(identity.distinguished_name)
        if self._thumbnail is not None:
            return self._thumbnail()
        return None


def _collect(controller: AccountController) -> tuple[list, list]:
    views: list = []
    avatars: list = []
    controller.viewChanged.connect(views.append)
    controller.avatarChanged.connect(avatars.append)
    return views, avatars


def test_view_shows_local_identity_before_any_lookup(qapp) -> None:
    source = FakeSource()

    controller = AccountController(source)

    assert source.lookup_calls == 0
    assert controller.identity is None
    assert controller.view.display_name == "builder"
    assert controller.view.notice is None


def test_start_runs_one_lookup_and_publishes_the_directory_view(qapp) -> None:
    source = FakeSource()
    controller = AccountController(source)
    views, _ = _collect(controller)

    controller.start()
    controller.start()

    assert _pump_until(qapp, lambda: bool(views) and bool(source.thumbnail_calls))
    assert source.lookup_calls == 1
    assert views[-1].display_name == "Jane Doe"
    assert views[-1].mail == "jane.doe@example.com"
    assert views[-1].organization == "Example Auto"
    assert controller.identity is not None
    assert controller.identity.source is IdentitySource.ACTIVE_DIRECTORY


def test_failed_lookup_keeps_the_windows_view_with_a_notice(qapp) -> None:
    def broken():
        raise RuntimeError("detail that must not reach the view")

    source = FakeSource(lookup=broken)
    controller = AccountController(source)
    views, _ = _collect(controller)

    controller.start()

    assert _pump_until(qapp, lambda: bool(views))
    assert controller.identity is None
    assert controller.view.display_name == "builder"
    assert "unavailable" in (controller.view.notice or "")
    assert "detail that must not reach the view" not in repr(controller.view)
    assert (IdentityWarning.DIRECTORY_UNAVAILABLE,) in source.local_calls


def test_slow_lookup_times_out_to_the_fallback_and_late_result_is_dropped(qapp) -> None:
    release = threading.Event()

    def slow():
        release.wait(_WAIT_MS / 1000)
        return resolve_identity(DOMAIN, DIRECTORY_ATTRIBUTES, ())

    source = FakeSource(lookup=slow)
    controller = AccountController(source, lookup_timeout_ms=50)
    views, _ = _collect(controller)
    try:
        controller.start()
        assert _pump_until(qapp, lambda: bool(views))
        assert "timed out" in (controller.view.notice or "")
        assert (IdentityWarning.DIRECTORY_TIMEOUT,) in source.local_calls
    finally:
        release.set()

    # The worker now finishes. Its result belongs to an invalidated job and must not be applied.
    _pump_until(qapp, lambda: False, timeout_ms=150)
    assert controller.identity is None
    assert "timed out" in (controller.view.notice or "")
    assert len(views) == 1


def test_photo_is_published_as_an_avatar_image(qapp) -> None:
    png = _png_bytes()
    source = FakeSource(thumbnail=lambda: png)
    controller = AccountController(source)
    _, avatars = _collect(controller)

    controller.start()

    assert _pump_until(qapp, lambda: bool(avatars))
    assert isinstance(avatars[0], QImage)
    assert not avatars[0].isNull()


def test_no_photo_is_requested_without_a_distinguished_name(qapp) -> None:
    no_dn = DirectoryAttributes(display_name="Jane Doe", mail="jane.doe@example.com")
    source = FakeSource(attributes=no_dn)
    controller = AccountController(source)
    views, avatars = _collect(controller)

    controller.start()

    assert _pump_until(qapp, lambda: bool(views))
    assert _pump_until(qapp, lambda: False, timeout_ms=100) is False
    assert source.thumbnail_calls == []
    assert avatars == []


def test_slow_photo_times_out_without_an_avatar(qapp) -> None:
    release = threading.Event()

    def slow_photo():
        release.wait(_WAIT_MS / 1000)
        return _png_bytes()

    source = FakeSource(thumbnail=slow_photo)
    controller = AccountController(source, photo_timeout_ms=50)
    views, avatars = _collect(controller)
    try:
        controller.start()
        assert _pump_until(qapp, lambda: bool(views))
        assert _pump_until(qapp, lambda: False, timeout_ms=200) is False
        assert avatars == []
    finally:
        release.set()


def test_missing_source_is_inert(qapp) -> None:
    controller = AccountController(None)

    controller.start()

    assert controller.view.display_name == "Windows account"
    assert controller.identity is None
