"""Light and Dark theme checks for the PowerPoint Overview card and Privacy password icons.

Each theme is applied with the real ThemeManager, so the stylesheet is the one the app installs. The checks read the
resolved colour tokens rather than hardcoded values, so they fail if a theme stops styling these controls.
"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app.theme.manager import ThemeManager
from app.theme.tokens import DARK_TOKENS, LIGHT_TOKENS


@pytest.fixture(scope="module")
def qapp():
    existing = QCoreApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        pytest.skip("a non-widget QCoreApplication is already running in this process")
    return existing or QApplication([])


@pytest.fixture(params=[DARK_TOKENS, LIGHT_TOKENS], ids=["dark", "light"])
def themed(qapp: QApplication, request):  # noqa: ANN001, ANN201
    ThemeManager.apply(qapp, request.param.name)
    yield request.param
    ThemeManager.apply(qapp, DARK_TOKENS.name)


def test_theme_tokens_differ_between_light_and_dark() -> None:
    assert DARK_TOKENS.card_bg != LIGHT_TOKENS.card_bg
    assert DARK_TOKENS.text_primary != LIGHT_TOKENS.text_primary
    assert DARK_TOKENS.icon != LIGHT_TOKENS.icon


def test_overview_card_is_styled_with_active_theme_tokens(qapp, themed) -> None:
    from app.testing.suite_card import SuiteCard
    from app.testing.suite_registry import PPTX_SUITE

    card = SuiteCard(PPTX_SUITE, lambda _suite_id: None)
    card.show()
    qapp.processEvents()
    try:
        assert card.objectName() == "infoCard"
        assert card.isVisible()
        assert card.isEnabled()
        # The card background and title come from the theme's own tokens.
        assert themed.card_bg in qapp.styleSheet()
        assert themed.text_primary in qapp.styleSheet()
        title = card.findChild(QLabel, "cardTitle")
        assert title is not None and title.isVisible()
        button = card.open_button
        assert button.objectName() == "primaryButton"
        assert button.isVisible() and button.isEnabled()
    finally:
        card.close()


def test_privacy_password_icons_use_active_theme_icon_colour(qapp, themed) -> None:
    from app.settings.privacy.excel_password_manager import PasswordRow

    row = PasswordRow("example-id", field_name="PowerPoint presentation password")
    row.show()
    qapp.processEvents()
    try:
        reveal = row.findChild(QPushButton, "passwordReveal")
        assert reveal is not None
        assert reveal.isVisible() and reveal.isEnabled()
        sheet = qapp.styleSheet()
        assert f"qproperty-iconColor: {themed.icon}" in sheet
        assert f"qproperty-iconColor: {themed.icon_disabled}" in sheet
    finally:
        row.close()
