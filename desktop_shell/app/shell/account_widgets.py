"""Account button, avatar rendering, and the flyout attached to the window's right edge under the title bar.

The flyout is a Qt.Popup: an outside click or Escape closes it. Its text comes only from AccountView.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QHideEvent, QImage, QKeyEvent, QPainter, QPainterPath, QPaintEvent, QPixmap, QResizeEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from app.identity.view_model import AccountView
from app.shell.widgets import color_property, set_flag
from app.theme.icons import draw_icon, themed_icon
from app.theme.manager import ThemeManager
from app.theme.tokens import METRICS

ACCOUNT_TOOLTIP = "Account"
ACCOUNT_ACCESSIBLE_NAME = "Open account information"
FLYOUT_ACCESSIBLE_NAME = "Account information"
VIEW_ACCOUNT_LABEL = "View account"
_ICON_PX = METRICS.history_icon_size
_BUTTON_IMAGE_INSET = 4


def flyout_position(window: QRect, title_bottom: int, flyout: QSize, available: QRect) -> QPoint:
    """Top-left for a flyout on the window's right edge under the title bar, kept inside `available`."""
    border = METRICS.window_border_width
    width = flyout.width()
    height = flyout.height()
    # The flyout's right border lands on the window's right border column, so there is no gap or double line.
    x = window.right() + 1 - width
    x = min(max(x, available.left()), available.right() + 1 - width)
    # The flyout's top border lands on the title bar's bottom border line.
    y = title_bottom - border
    y = min(max(y, available.top()), available.bottom() + 1 - height)
    return QPoint(x, y)


def avatar_pixmap(size: int, image: QImage | None, initials: str) -> QPixmap:
    """Circular avatar: the photo when one is available, otherwise initials, otherwise the account glyph."""
    tokens = ThemeManager.tokens(ThemeManager.current())
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    rect = QRectF(0, 0, size, size)
    if image is not None and not image.isNull():
        _draw_circular_image(painter, rect, image)
    else:
        circle = QPainterPath()
        circle.addEllipse(rect)
        painter.fillPath(circle, QColor(tokens.selected_bg))
        if initials:
            font = painter.font()
            font.setPixelSize(max(12, round(size * 0.36)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(tokens.text_primary))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), initials)
        else:
            inset = size * 0.25
            glyph = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
            draw_icon(painter, glyph, "account", QColor(tokens.icon))
    painter.end()
    return pixmap


def _draw_circular_image(painter: QPainter, rect: QRectF, image: QImage) -> None:
    scaled = image.scaled(
        int(rect.width()),
        int(rect.height()),
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )
    clip = QPainterPath()
    clip.addEllipse(rect)
    painter.save()
    painter.setClipPath(clip)
    x = rect.left() + (rect.width() - scaled.width()) / 2
    y = rect.top() + (rect.height() - scaled.height()) / 2
    painter.drawImage(QPointF(x, y), scaled)
    painter.restore()


class AccountButton(QPushButton):
    """Circular title-bar button. Shows the photo when one is loaded, otherwise the account glyph."""

    iconColor = color_property("_icon_color")

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("accountButton")
        self.setFixedSize(METRICS.account_button_size, METRICS.account_button_size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Unlike IconButton, this control must be reachable with Tab and activated with Enter or Space.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip(ACCOUNT_TOOLTIP)
        self.setAccessibleName(ACCOUNT_ACCESSIBLE_NAME)
        self._icon_color = QColor(ThemeManager.tokens(ThemeManager.current()).icon)
        self._image: QImage | None = None
        set_flag(self, "open", False)

    def set_avatar(self, image: QImage | None) -> None:
        self._image = image if image is not None and not image.isNull() else None
        self.update()

    def set_open(self, open_: bool) -> None:
        set_flag(self, "open", open_)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._image is not None:
            inset = float(_BUTTON_IMAGE_INSET)
            rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
            _draw_circular_image(painter, rect, self._image)
        else:
            size = float(_ICON_PX)
            rect = QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size)
            draw_icon(painter, rect, "account", self._icon_color)
        painter.end()


class AccountFlyout(QFrame):
    """Read-only account card. Attaches to the window's right edge under the title bar; closes on outside click or Escape."""

    viewAccountRequested = Signal()
    closed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("accountFlyout")
        self.setAccessibleName(FLYOUT_ACCESSIBLE_NAME)
        # An outside press only closes the flyout; the account button does not receive that click.
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay, True)
        self.setFixedWidth(METRICS.account_flyout_width)
        self._image: QImage | None = None
        self._initials = ""

        pad = METRICS.account_flyout_padding
        root = QVBoxLayout(self)
        root.setContentsMargins(pad, pad, pad, pad)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._avatar = QLabel(self)
        self._avatar.setObjectName("accountAvatarImage")
        self._avatar.setFixedSize(METRICS.account_avatar_size, METRICS.account_avatar_size)
        header.addWidget(self._avatar, 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        text.setSpacing(2)
        self._organization = _ElidedLabel("accountOrganization")
        self._name = _ElidedLabel("accountName")
        self._mail = _ElidedLabel("accountDetail")
        self._account = _ElidedLabel("accountDetail")
        for label in (self._organization, self._name, self._mail, self._account):
            text.addWidget(label)
        header.addLayout(text, 1)
        root.addLayout(header)

        self._notice = QLabel()
        self._notice.setObjectName("accountNotice")
        self._notice.setWordWrap(True)
        self._notice.setVisible(False)
        root.addWidget(self._notice)

        self._view_link = QPushButton(VIEW_ACCOUNT_LABEL, self)
        self._view_link.setObjectName("accountViewLink")
        self._view_link.setCursor(Qt.CursorShape.PointingHandCursor)
        self._view_link.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._view_link.clicked.connect(self._on_view_clicked)
        root.addWidget(self._view_link)
        self._refresh_link_icon()

    def set_view(self, view: AccountView) -> None:
        self._initials = view.initials
        # The account line is hidden when it repeats the email, so no duplicate row appears.
        account = view.account if view.account != view.mail else None
        self._organization.set_full_text(view.organization)
        self._name.set_full_text(view.display_name)
        self._mail.set_full_text(view.mail)
        self._account.set_full_text(account)
        self._notice.setText(view.notice or "")
        self._notice.setVisible(bool(view.notice))
        self._refresh_avatar()

    def set_avatar(self, image: QImage | None) -> None:
        self._image = image if image is not None and not image.isNull() else None
        self._refresh_avatar()

    def show_attached(self, title_bar: QWidget, window: QWidget) -> None:
        self.ensurePolished()
        self.adjustSize()
        self._refresh_avatar()
        self._refresh_link_icon()
        title_bottom = title_bar.mapToGlobal(QPoint(0, title_bar.height())).y()
        available = window.screen().availableGeometry()
        # Move before show() so the flyout never appears at a stale position.
        self.move(flyout_position(window.geometry(), title_bottom, self.size(), available))
        self.show()
        self._view_link.setFocus(Qt.FocusReason.PopupFocusReason)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event: QHideEvent) -> None:
        super().hideEvent(event)
        self.closed.emit()

    def _on_view_clicked(self) -> None:
        self.close()
        self.viewAccountRequested.emit()

    def _refresh_avatar(self) -> None:
        size = METRICS.account_avatar_size
        self._avatar.setPixmap(avatar_pixmap(size, self._image, self._initials))

    def _refresh_link_icon(self) -> None:
        tokens = ThemeManager.tokens(ThemeManager.current())
        self._view_link.setIcon(themed_icon("external", QColor(tokens.accent), _ICON_PX))


class _ElidedLabel(QLabel):
    """Single-line row that elides to the flyout width; the full value stays in the tooltip."""

    def __init__(self, object_name: str) -> None:
        super().__init__()
        self.setObjectName(object_name)
        # Ignored width keeps a long value from widening the flyout or feeding back into layout.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._full = ""
        self.setVisible(False)

    def set_full_text(self, text: str | None) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        self.setVisible(bool(self._full))
        self._elide()

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, self.width()))
