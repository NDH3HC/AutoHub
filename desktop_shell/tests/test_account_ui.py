"""Account button, flyout, and title bar wiring. Offscreen only: no real AD, no outside-click or focus-return checks (those are manual)."""

from __future__ import annotations

import inspect
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from app.identity.models import DirectoryAttributes, WindowsAccount
from app.identity.resolver import resolve_identity
from app.identity.view_model import AccountView
from app.jobs.office_job import shutdown_office_jobs
from app.main_window import MainWindow
from app.modules.demo_modules import create_demo_modules
from app.modules.registry import ModuleRegistry
from app.shell import account_widgets
from app.shell.account_widgets import (
    ACCOUNT_ACCESSIBLE_NAME,
    ACCOUNT_TOOLTIP,
    AccountButton,
    AccountFlyout,
    avatar_pixmap,
    flyout_position,
)
from app.shell.title_bar import TitleBar
from app.theme.tokens import METRICS

_WAIT_MS = 10_000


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


def _view(**overrides) -> AccountView:  # noqa: ANN003
    values = dict(
        display_name="Jane Doe",
        initials="JD",
        mail="jane.doe@example.com",
        account="CORP\\jdoe",
        organization="Example Auto",
        notice=None,
    )
    values.update(overrides)
    return AccountView(**values)


def _labels(flyout: QWidget, object_name: str) -> list[QLabel]:
    return flyout.findChildren(QLabel, object_name)


def _host_window(qapp, x: int = 100, y: int = 50, width: int = 600, height: int = 400) -> tuple[QWidget, TitleBar]:  # noqa: ANN001
    window = QWidget()
    window.resize(width, height)
    window.move(x, y)
    title = TitleBar(window)
    title.setGeometry(0, 0, width, METRICS.title_bar_height)
    window.show()
    qapp.processEvents()
    return window, title


# --- Account button -------------------------------------------------------------------------------


def test_account_button_geometry_tooltip_name_cursor_and_focus(qapp) -> None:
    button = AccountButton()

    assert 30 <= button.width() <= 34
    assert button.width() == button.height()
    assert button.objectName() == "accountButton"
    assert button.toolTip() == ACCOUNT_TOOLTIP == "Account"
    assert button.accessibleName() == ACCOUNT_ACCESSIBLE_NAME == "Open account information"
    assert button.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert button.focusPolicy() == Qt.FocusPolicy.StrongFocus


def test_account_button_open_state_is_a_property(qapp) -> None:
    button = AccountButton()

    assert button.property("open") == "false"
    button.set_open(True)
    assert button.property("open") == "true"
    button.set_open(False)
    assert button.property("open") == "false"


def test_avatar_pixmap_renders_photo_initials_and_glyph(qapp) -> None:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.blue)

    for pixmap in (
        avatar_pixmap(48, image, "JD"),
        avatar_pixmap(48, None, "JD"),
        avatar_pixmap(48, None, ""),
    ):
        assert pixmap.width() == 48
        assert pixmap.height() == 48
        assert not pixmap.isNull()


# --- Flyout content ---------------------------------------------------------------------------


def test_flyout_size_and_name(qapp) -> None:
    flyout = AccountFlyout()

    assert 300 <= flyout.width() <= 340
    assert flyout.objectName() == "accountFlyout"
    assert flyout.accessibleName() == "Account information"


def test_flyout_hides_rows_without_values(qapp) -> None:
    flyout = AccountFlyout()

    flyout.set_view(_view(organization=None, mail=None, account=None, notice=None))

    assert _labels(flyout, "accountName")[0].text() == "Jane Doe"
    assert _labels(flyout, "accountName")[0].isVisibleTo(flyout)
    assert not _labels(flyout, "accountOrganization")[0].isVisibleTo(flyout)
    assert not any(label.isVisibleTo(flyout) for label in _labels(flyout, "accountDetail"))
    assert not _labels(flyout, "accountNotice")[0].isVisibleTo(flyout)


def test_flyout_hides_account_row_when_it_repeats_the_email(qapp) -> None:
    flyout = AccountFlyout()

    flyout.set_view(_view(mail="jdoe@corp.example.com", account="jdoe@corp.example.com"))

    mail_row, account_row = _labels(flyout, "accountDetail")
    assert mail_row.text() == "jdoe@corp.example.com"
    assert mail_row.isVisibleTo(flyout)
    assert not account_row.isVisibleTo(flyout)


def test_flyout_shows_domain_account_row_when_it_differs(qapp) -> None:
    flyout = AccountFlyout()

    flyout.set_view(_view())

    mail_row, account_row = _labels(flyout, "accountDetail")
    assert mail_row.isVisibleTo(flyout)
    assert account_row.isVisibleTo(flyout)
    assert account_row.text() == "CORP\\jdoe"


def test_flyout_shows_notice_when_present(qapp) -> None:
    flyout = AccountFlyout()

    flyout.set_view(_view(notice="Directory details are unavailable. Showing Windows account details."))

    notice = _labels(flyout, "accountNotice")[0]
    assert notice.isVisibleTo(flyout)
    assert "unavailable" in notice.text()


def test_flyout_view_link_emits_and_closes(qapp) -> None:
    window, title = _host_window(qapp)
    flyout = AccountFlyout()
    flyout.set_view(_view())
    requested: list[bool] = []
    closed: list[bool] = []
    flyout.viewAccountRequested.connect(lambda: requested.append(True))
    flyout.closed.connect(lambda: closed.append(True))
    flyout.show_attached(title, window)
    qapp.processEvents()

    link = flyout.findChild(QPushButton, "accountViewLink")
    assert link is not None
    link.click()
    qapp.processEvents()

    assert requested == [True]
    assert closed == [True]
    window.close()


def test_escape_closes_the_flyout_and_reports_closed(qapp) -> None:
    window, title = _host_window(qapp)
    flyout = AccountFlyout()
    flyout.set_view(_view())
    closed: list[bool] = []
    flyout.closed.connect(lambda: closed.append(True))
    flyout.show_attached(title, window)
    qapp.processEvents()
    assert flyout.isVisible()

    QApplication.sendEvent(flyout, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    qapp.processEvents()

    assert not flyout.isVisible()
    assert closed == [True]
    window.close()


# --- Flyout position ---------------------------------------------------------------------------


_AVAILABLE = QRect(0, 0, 1920, 1040)
_FLYOUT = QSize(320, 200)
_WINDOW = QRect(100, 50, 900, 600)  # right edge 999
_TITLE_BOTTOM = 98  # window top 50 + title bar height 48


def test_flyout_right_edge_meets_the_window_right_edge() -> None:
    point = flyout_position(_WINDOW, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    assert point.x() + _FLYOUT.width() - 1 == _WINDOW.right()
    assert point.x() == 680


def test_flyout_top_sits_on_the_title_bar_bottom_border() -> None:
    point = flyout_position(_WINDOW, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    assert _TITLE_BOTTOM - point.y() == METRICS.window_border_width
    assert point.y() == 97


def test_flyout_position_uses_window_geometry_not_cursor_or_button() -> None:
    source = inspect.getsource(account_widgets)

    assert "QCursor" not in source
    assert "devicePixelRatio" not in source


def test_moving_the_window_moves_the_flyout_with_it() -> None:
    base = flyout_position(_WINDOW, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    moved = flyout_position(_WINDOW.translated(40, 25), _TITLE_BOTTOM + 25, _FLYOUT, _AVAILABLE)

    assert moved == base + QPoint(40, 25)


def test_resizing_the_window_recalculates_the_right_edge() -> None:
    wider = QRect(_WINDOW.x(), _WINDOW.y(), 1100, _WINDOW.height())

    point = flyout_position(wider, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    assert point.x() == 880
    assert point.x() + _FLYOUT.width() - 1 == wider.right()


def test_window_past_the_right_screen_edge_clamps_the_flyout() -> None:
    off_right = QRect(1500, 50, 900, 600)

    point = flyout_position(off_right, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    assert point.x() + _FLYOUT.width() - 1 == _AVAILABLE.right()


def test_window_past_the_left_screen_edge_clamps_the_flyout() -> None:
    off_left = QRect(-200, 50, 300, 600)

    point = flyout_position(off_left, _TITLE_BOTTOM, _FLYOUT, _AVAILABLE)

    assert point.x() == _AVAILABLE.left()


def test_flyout_is_clamped_above_the_screen_bottom() -> None:
    point = flyout_position(_WINDOW, 900, _FLYOUT, _AVAILABLE)

    assert point.y() + _FLYOUT.height() - 1 == _AVAILABLE.bottom()


def test_flyout_is_positioned_once_before_it_is_shown(qapp, monkeypatch) -> None:  # noqa: ANN001
    window, title = _host_window(qapp)
    flyout = AccountFlyout()
    flyout.set_view(_view())
    moves: list[tuple[QPoint, bool]] = []
    original_move = flyout.move

    def spy_move(point: QPoint) -> None:
        moves.append((QPoint(point), flyout.isVisible()))
        original_move(point)

    monkeypatch.setattr(flyout, "move", spy_move)
    try:
        flyout.show_attached(title, window)
        qapp.processEvents()

        assert len(moves) == 1
        assert moves[0][1] is False  # not visible yet when positioned
        assert flyout.pos() == moves[0][0]
    finally:
        flyout.close()
        window.close()


def test_flyout_on_the_window_edge_matches_the_frame_after_show(qapp) -> None:
    window, title = _host_window(qapp)
    title.set_account_view(_view())
    try:
        title.findChild(AccountButton).click()
        qapp.processEvents()
        flyout = title._account_flyout

        assert flyout.isVisible()
        assert flyout.geometry().right() == window.geometry().right()
        assert flyout.geometry().top() == title.mapToGlobal(QPoint(0, title.height())).y() - METRICS.window_border_width
    finally:
        window.close()


def test_pinned_and_unpinned_flyout_positions_match(qapp) -> None:
    window, title = _host_window(qapp)
    title.set_account_view(_view())
    flyout = title._account_flyout
    positions: list[QPoint] = []
    try:
        for pinned in (False, True, False):
            title.set_pinned(pinned)
            flyout.show_attached(title, window)
            qapp.processEvents()
            positions.append(QPoint(flyout.pos()))
            flyout.close()
            qapp.processEvents()
    finally:
        window.close()

    assert positions[0] == positions[1] == positions[2]


def test_main_window_flyout_follows_the_window_after_it_moves(qapp) -> None:
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    window = MainWindow(registry, identity_source=_FakeSource())
    window.show()
    qapp.processEvents()
    try:
        window.resize(640, 480)
        window.move(120, 60)
        qapp.processEvents()
        window.title_bar.findChild(AccountButton).click()
        qapp.processEvents()
        flyout = window.title_bar._account_flyout

        # MainWindow's minimum width can exceed the offscreen screen, so the expected edge is clamped to the screen.
        expected_right = min(window.geometry().right(), window.screen().availableGeometry().right())
        assert flyout.isVisible()
        assert flyout.geometry().right() == expected_right
        assert flyout.geometry().top() == window.title_bar.mapToGlobal(QPoint(0, window.title_bar.height())).y() - METRICS.window_border_width
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


# --- Flyout text fit ----------------------------------------------------------------------------


def test_long_single_line_values_elide_to_the_flyout_width(qapp) -> None:
    flyout = AccountFlyout()
    long_mail = "very.long.mailbox.name." * 8 + "example.com"
    flyout.set_view(_view(display_name="N" * 160, mail=long_mail, account="CORP\\" + "u" * 120))
    flyout.show()
    qapp.processEvents()
    try:
        name = _labels(flyout, "accountName")[0]
        mail = _labels(flyout, "accountDetail")[0]

        assert name.toolTip() == "N" * 160
        assert name.text().endswith("\u2026")
        assert name.fontMetrics().horizontalAdvance(name.text()) <= name.width()
        assert mail.toolTip() == long_mail
        assert mail.fontMetrics().horizontalAdvance(mail.text()) <= mail.width()
        assert flyout.width() == METRICS.account_flyout_width <= 340
    finally:
        flyout.close()


# --- Title bar wiring -----------------------------------------------------------------------------


def test_account_button_sits_after_more_and_before_window_controls(qapp) -> None:
    bar = TitleBar()
    layout = bar.layout()
    more = bar.findChild(QPushButton, "moreButton")
    account = bar.findChild(AccountButton)

    assert account is not None and more is not None
    assert layout.indexOf(account) == layout.indexOf(more) + 1
    assert layout.itemAt(layout.indexOf(account) + 1).widget().objectName() == "windowControl"


def test_more_and_pin_keep_their_existing_object_names_and_pin_stays_hidden(qapp) -> None:
    bar = TitleBar()

    assert bar.findChild(QPushButton, "moreButton") is not None
    pin = bar.findChild(QPushButton, "pinButton")
    assert pin is not None
    assert not pin.isVisibleTo(bar)


def test_title_bar_button_toggles_the_flyout(qapp) -> None:
    bar = TitleBar()
    bar.show()
    qapp.processEvents()
    bar.set_account_view(_view())

    bar.findChild(AccountButton).click()
    assert bar.account_flyout_visible()
    assert bar.findChild(AccountButton).property("open") == "true"

    bar.findChild(AccountButton).click()
    qapp.processEvents()
    assert not bar.account_flyout_visible()
    assert bar.findChild(AccountButton).property("open") == "false"
    bar.close()


def test_opening_more_closes_the_account_flyout(qapp) -> None:
    bar = TitleBar()
    bar.show()
    qapp.processEvents()
    bar.set_account_view(_view())
    bar.findChild(AccountButton).click()
    assert bar.account_flyout_visible()

    bar.findChild(QPushButton, "moreButton").click()
    qapp.processEvents()

    assert not bar.account_flyout_visible()
    bar.close()


def test_view_and_avatar_are_pushed_to_the_title_bar(qapp) -> None:
    bar = TitleBar()
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.green)

    bar.set_account_view(_view(display_name="Pushed Name"))
    bar.set_account_avatar(image)

    assert _labels(bar._account_flyout, "accountName")[0].text() == "Pushed Name"
    assert bar._account._image is not None


# --- MainWindow integration -------------------------------------------------------------------


class _FakeSource:
    def __init__(self) -> None:
        self.lookups = 0

    def local_identity(self, warnings=()):  # noqa: ANN001
        return resolve_identity(WindowsAccount(username="builder", domain="PC-01", is_local=True), None, tuple(warnings))

    def lookup(self):  # noqa: ANN201
        self.lookups += 1
        account = WindowsAccount(username="jdoe", domain="CORP", is_local=False)
        return resolve_identity(account, DirectoryAttributes(display_name="Jane Doe", mail="jane.doe@example.com"), ())

    def thumbnail(self, identity):  # noqa: ANN001, ANN201
        return None


def test_main_window_runs_one_lookup_on_show_and_fills_the_flyout(qapp) -> None:
    registry = ModuleRegistry()
    for module in create_demo_modules():
        registry.register(module)
    source = _FakeSource()
    window = MainWindow(registry, identity_source=source)
    window.show()
    qapp.processEvents()
    try:
        assert _pump_until(qapp, lambda: window._account.identity is not None)
        assert source.lookups == 1
        flyout = window.title_bar._account_flyout
        assert _labels(flyout, "accountName")[0].text() == "Jane Doe"
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()
