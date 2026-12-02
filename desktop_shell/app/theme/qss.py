"""Stylesheet template filled from design tokens; the only place shell QSS is written."""

from __future__ import annotations

from dataclasses import asdict
from string import Template

from app.theme.tokens import Metrics, ThemeTokens

_TEMPLATE = Template(
    """
* { font-family: "$font_family"; font-size: ${font_size}px; color: $text_primary; }
QToolTip { background: $card_bg; color: $text_primary; border: 1px solid $border_strong; padding: 4px 6px; }

QWidget#windowRoot { background: transparent; border: none; }

QFrame#titleBar { background: $title_bar_bg; border-bottom: 1px solid $border; }
QPushButton#historyButton, QPushButton#moreButton, QPushButton#pinButton, QPushButton#windowControl, QPushButton#closeControl {
    background: transparent; border: none; border-radius: ${control_radius}px; qproperty-iconColor: $icon;
}
QPushButton#historyButton:hover, QPushButton#moreButton:hover, QPushButton#pinButton:hover, QPushButton#windowControl:hover { background: $hover_bg; }
QPushButton#historyButton:pressed, QPushButton#moreButton:pressed, QPushButton#pinButton:pressed, QPushButton#windowControl:pressed { background: $pressed_bg; }
QPushButton#pinButton { qproperty-iconColor: $accent; }
QMenu#moreMenu {
    background: $card_bg; color: $text_primary; border: 1px solid $border_strong;
    border-radius: ${card_radius}px; padding: 5px;
}
QMenu#moreMenu::item { background: transparent; padding: 10px; border-radius: ${control_radius}px; }
QMenu#moreMenu::item:selected { background: $hover_bg; color: $text_primary; }
QMenu#moreMenu::icon { padding-left: 6px; }
QMenu#moreMenu::separator { height: 1px; background: $border; margin: 5px 8px; }
QMenu#trayMenu {
    background: $card_bg; color: $text_primary; border: 1px solid $border_strong;
    border-radius: ${card_radius}px; padding: ${tray_menu_padding}px;
}
QMenu#trayMenu::item {
    background: transparent; padding: ${tray_menu_item_padding_y}px ${tray_menu_item_padding_x}px; border-radius: ${control_radius}px;
}
QMenu#trayMenu::item:selected { background: $hover_bg; color: $text_primary; }
QMenu#trayMenu::separator { height: 1px; background: $border; margin: 4px 6px; }
QPushButton#historyButton:disabled { qproperty-iconColor: $icon_disabled; }
QPushButton#titleToggle { background: transparent; border: 1px solid transparent; border-radius: ${control_radius}px; qproperty-iconColor: $icon; }
QPushButton#titleToggle:hover { background: $hover_bg; }
QPushButton#titleToggle:pressed { background: $pressed_bg; }
QPushButton#titleToggle[active="true"] { background: $selected_bg; border: 1px solid $border_strong; }
QPushButton#titleToggle[active="true"]:hover { background: $hover_bg; }
QPushButton#closeControl:hover { background: $danger; qproperty-iconColor: #ffffff; }
QPushButton#closeControl:pressed { background: $danger_pressed; qproperty-iconColor: #ffffff; }
QPushButton#accountButton { background: transparent; border: none; border-radius: ${account_button_radius}px; qproperty-iconColor: $icon; }
QPushButton#accountButton:hover { background: $hover_bg; }
QPushButton#accountButton:pressed { background: $pressed_bg; }
QPushButton#accountButton:focus { border: 1px solid $focus_border; }
QPushButton#accountButton[open="true"] { background: $selected_bg; border: 1px solid $border_strong; }
QFrame#accountFlyout { background: $card_bg; border: 1px solid $border_strong; border-radius: ${card_radius}px; }
QLabel#accountOrganization { color: $text_muted; font-size: ${font_size_caption}px; font-weight: 600; }
QLabel#accountName { color: $text_primary; font-size: ${font_size_heading}px; font-weight: 600; }
QLabel#accountDetail { color: $text_secondary; font-size: ${font_size_caption}px; }
QLabel#accountNotice { color: $text_muted; font-size: ${font_size_caption}px; }
QPushButton#accountViewLink { background: transparent; border: none; color: $accent; padding: 0px; text-align: left; qproperty-iconColor: $accent; }
QPushButton#accountViewLink:hover { color: $text_primary; }
QPushButton#accountViewLink:focus { border: 1px solid $focus_border; border-radius: ${control_radius}px; }

QFrame#searchBox { background: $input_bg; border: 1px solid $input_border; border-radius: ${surface_radius}px; }
QFrame#searchBox:hover { background: $input_focus_bg; }
QFrame#searchBox[focused="true"] { background: $input_focus_bg; border: 1px solid $accent; }
#searchIcon { qproperty-iconColor: $icon_muted; }
QLineEdit#searchInput { background: transparent; border: none; padding: 0px; selection-background-color: $accent; selection-color: $accent_text; }

QFrame#appBar { background: $rail_bg; border-right: 1px solid $border; }
QPushButton#appBarItem {
    background: transparent; border: none; border-radius: 0px;
    qproperty-iconColor: $icon_muted; qproperty-textColor: $text_secondary; qproperty-indicatorColor: transparent;
}
QPushButton#appBarItem:hover { background: $hover_bg; qproperty-iconColor: $text_secondary; qproperty-textColor: $text_primary; }
QPushButton#appBarItem[selected="true"] {
    background: $selected_bg; qproperty-iconColor: $text_primary; qproperty-textColor: $text_primary; qproperty-indicatorColor: $accent;
}

QFrame#navigationPanel { background: transparent; border: none; }
QFrame#navigationBody { background: $nav_bg; }
QFrame#navigationResizeHandle { background: transparent; border-right: 1px solid $border; }
QFrame#navigationResizeHandle:hover { background: $hover_bg; }
QFrame#navigationCollapsedRail { background: $nav_bg; border-right: 1px solid $border; qproperty-gripColor: $icon_muted; }
QFrame#navigationCollapsedRail:hover { background: $hover_bg; }
QLabel#navigationRailTooltip { background: $card_bg; color: $text_primary; border: 1px solid $border_strong; border-radius: ${control_radius}px; padding: 4px 8px; }
QLabel#navTitle { color: $text_primary; font-size: 20px; font-weight: 600; }
QLabel#navSection { color: $text_muted; font-size: ${font_size_caption}px; font-weight: 600; }
QLabel#navGroupLabel { color: $text_muted; font-size: ${font_size_caption}px; font-weight: 600; padding: 10px 10px 2px 10px; }
QPushButton#navigationItem { background: transparent; border: none; border-radius: ${control_radius}px; qproperty-iconColor: $icon; qproperty-textColor: $text_secondary; }
QPushButton#navigationItem:hover { background: $hover_bg; qproperty-textColor: $text_primary; }
QPushButton#navigationItem[selected="true"] { background: $selected_bg; qproperty-iconColor: $text_primary; qproperty-textColor: $text_primary; }

QScrollArea#contentScroll { background: transparent; border: none; }
QScrollArea#contentScroll QWidget#qt_scrollarea_viewport { background: transparent; }
QWidget#pageCanvas { background: transparent; }
QLabel#pageEyebrow { color: $text_muted; font-size: ${font_size_caption}px; font-weight: 600; }
QLabel#pageTitle { color: $text_primary; font-size: ${font_size_title}px; font-weight: 600; }
QLabel#pageDescription { color: $text_secondary; }
#pageIcon { qproperty-iconColor: $accent; }
QLabel#sectionTitle { color: $text_primary; font-size: ${font_size_heading}px; font-weight: 600; }
QFrame#infoCard { background: $card_bg; border: 1px solid $border; border-radius: ${card_radius}px; }
QFrame#infoCard:hover { background: $card_hover_bg; border-color: $border_strong; }
#cardIcon { qproperty-iconColor: $accent; }
QLabel#cardTitle { color: $text_primary; font-size: ${font_size_heading}px; font-weight: 600; }
QLabel#cardDescription { color: $text_secondary; }
QLabel#emptyState { color: $text_muted; border: 1px dashed $border_strong; border-radius: ${card_radius}px; padding: 16px; }
QPushButton#primaryButton { background: $accent; color: $accent_text; border: none; border-radius: ${control_radius}px; padding: 6px 16px; min-height: 22px; }
QPushButton#primaryButton:hover { background: $accent_hover; }
QPushButton#primaryButton:pressed { background: $accent_pressed; }
QPushButton#primaryButton:disabled { background: $hover_bg; color: $text_disabled; }
QPushButton#secondaryButton { background: transparent; color: $text_primary; border: 1px solid $border_strong; border-radius: ${control_radius}px; padding: 6px 16px; min-height: 22px; }
QPushButton#secondaryButton:hover { background: $hover_bg; }
QPushButton#secondaryButton:pressed { background: $pressed_bg; }
QPushButton#secondaryButton:disabled { color: $text_disabled; border: 1px solid $border; }
QPushButton:focus { border: 1px solid $focus_border; }
QCheckBox#testCheck, QCheckBox#settingsCheck { color: $text_primary; spacing: 8px; padding: 2px 0px; }
QCheckBox#testCheck:disabled, QCheckBox#settingsCheck:disabled { color: $text_disabled; }
QCheckBox#testCheck::indicator, QCheckBox#settingsCheck::indicator { width: 16px; height: 16px; border: 1px solid $border_strong; border-radius: 3px; background: $input_bg; }
QCheckBox#testCheck::indicator:hover, QCheckBox#settingsCheck::indicator:hover { border: 1px solid $accent; }
QCheckBox#testCheck::indicator:checked, QCheckBox#settingsCheck::indicator:checked { background: $accent; border: 1px solid $accent; }
QCheckBox#testCheck::indicator:disabled, QCheckBox#settingsCheck::indicator:disabled { background: $hover_bg; border: 1px solid $border; }
QProgressBar#suiteProgress { background: $hover_bg; border: none; border-radius: 3px; min-height: 8px; max-height: 8px; text-align: center; color: transparent; }
QProgressBar#suiteProgress::chunk { background: $accent; border-radius: 3px; }
QListWidget#resultRows { background: $card_bg; color: $text_primary; border: 1px solid $border; border-radius: ${card_radius}px; padding: 4px; outline: none; }
QListWidget#resultRows::item { padding: 6px 8px; border-radius: ${control_radius}px; }
QListWidget#resultRows::item:hover { background: $hover_bg; }
QListWidget#resultRows::item:selected { background: $selected_bg; color: $text_primary; }
QLabel#resultDetails { color: $text_secondary; }
QLabel#ecuValue { color: $text_primary; font-weight: 600; }
QLabel#ecuValue[status="active"] { color: $accent; }
QLabel#ecuValue[status="inactive"] { color: $text_muted; font-weight: 400; }
QTableWidget#resultRows { background: $card_bg; color: $text_primary; gridline-color: $separator; border: 1px solid $border; border-radius: ${card_radius}px; selection-background-color: $selected_bg; selection-color: $text_primary; alternate-background-color: $card_hover_bg; }
QTableWidget#resultRows::item { padding: 4px 8px; }
QTableWidget#resultRows::item:hover { background: $hover_bg; }
QTableWidget#resultRows::item:selected { background: $selected_bg; color: $text_primary; }
QTableWidget#resultRows QHeaderView::section { background: $card_bg; color: $text_secondary; border: none; border-bottom: 1px solid $border; padding: 6px 8px; font-weight: 600; }
QTableWidget#resultRows QTableCornerButton::section { background: $card_bg; border: none; }

QFrame#settingsSidebar { background: $nav_bg; border-right: 1px solid $border; }
QLabel#settingsSidebarHeader { color: $text_primary; font-size: 20px; font-weight: 600; }
QLineEdit#settingsSearch { background: $input_bg; color: $text_primary; border: 1px solid $input_border; border-radius: ${surface_radius}px; padding: 6px 10px; selection-background-color: $accent; }
QLineEdit#settingsSearch:hover { border: 1px solid $border_strong; }
QLineEdit#settingsSearch:focus { border: 1px solid $focus_border; }
QLineEdit#settingsSearch:disabled { color: $text_disabled; border: 1px solid $border; }
QPushButton#settingsSearchResult { background: transparent; color: $text_secondary; border: none; border-radius: ${surface_radius}px; padding: 6px 10px; text-align: left; }
QPushButton#settingsSearchResult:hover { background: $hover_bg; color: $text_primary; }
QPushButton#settingsSearchResult:focus { border: 1px solid $focus_border; }
QWidget#appearancePage, QWidget#settingsContent { background: $content_bg; }
QLabel#settingsPageTitle { color: $text_primary; font-size: 24px; font-weight: 600; }
QFrame#settingsSeparator { background: $border; max-height: 1px; min-height: 1px; border: none; }
QFrame#settingsCard { background: $card_bg; border: 1px solid $border; border-radius: 8px; }
QLabel#settingsCardTitle { color: $text_primary; font-size: ${font_size_heading}px; font-weight: 600; }
QLabel#settingsCardDescription { color: $text_secondary; }
QLabel#settingRowTitle { color: $text_primary; }
QLabel#settingRowDescription { color: $text_secondary; font-size: ${font_size_caption}px; }
QLabel#settingStateLabel { color: $text_secondary; }
QLabel#settingsNotice { color: $text_secondary; font-size: ${font_size_caption}px; padding-left: 26px; }
QFrame#contentOpenCard { background: $input_bg; border: 1px solid $border; border-radius: ${surface_radius}px; }
QFrame#contentOpenCard:hover { border: 1px solid $border_strong; }
QFrame#contentOpenCard[selected="true"] { background: $selected_bg; border: 1px solid $accent; }
QRadioButton#contentOpenRadio { color: $text_primary; spacing: 8px; padding: 2px 0px; }
QRadioButton#contentOpenRadio:disabled { color: $text_disabled; }
QRadioButton#contentOpenRadio::indicator { width: 14px; height: 14px; border: 1px solid $border_strong; border-radius: 7px; background: $input_bg; }
QRadioButton#contentOpenRadio::indicator:hover { border: 1px solid $accent; }
QRadioButton#contentOpenRadio::indicator:checked { background: $accent; border: 3px solid $input_bg; }
QWidget#excelPasswordManager { background: $content_bg; }
QPushButton#breadcrumbLink { background: transparent; border: none; color: $accent; padding: 0px; }
QPushButton#breadcrumbLink:hover { color: $text_primary; }
QLabel#breadcrumbChevron { color: $text_secondary; }
QLabel#breadcrumbCurrent { color: $text_primary; }
QFrame#unsavedBar { background: $card_bg; border: 1px solid $border_strong; border-radius: ${card_radius}px; }
QLabel#unsavedBarText { color: $text_primary; }
QLabel#passwordDialogTitle { color: $text_primary; font-size: 20px; font-weight: 600; }
QLabel#passwordDialogDescription { color: $text_secondary; }
QScrollArea#passwordScroll { background: transparent; border: none; }
QScrollArea#passwordScroll QWidget#qt_scrollarea_viewport, QWidget#passwordList { background: transparent; }
QWidget#passwordRow { background: transparent; }
QLabel#passwordIndex { color: $text_muted; font-size: ${font_size_caption}px; min-width: 18px; }
QLineEdit#passwordEdit { background: $input_bg; color: $text_primary; border: 1px solid $input_border; border-radius: ${control_radius}px; padding: 6px 10px; selection-background-color: $accent; }
QLineEdit#passwordEdit:hover { border: 1px solid $border_strong; }
QLineEdit#passwordEdit:focus { border: 1px solid $focus_border; }
QLabel#passwordError { color: $danger; font-size: ${font_size_caption}px; }
QLabel#passwordNotice { color: $danger; }
QPushButton#passwordReveal, QPushButton#passwordMoveUp, QPushButton#passwordMoveDown { background: transparent; border: none; border-radius: ${control_radius}px; qproperty-iconColor: $icon; }
QPushButton#passwordReveal:hover, QPushButton#passwordMoveUp:hover, QPushButton#passwordMoveDown:hover { background: $hover_bg; qproperty-iconColor: $text_primary; }
QPushButton#passwordReveal:pressed, QPushButton#passwordMoveUp:pressed, QPushButton#passwordMoveDown:pressed { background: $pressed_bg; qproperty-iconColor: $accent; }
QPushButton#passwordReveal:checked { qproperty-iconColor: $accent; }
QPushButton#passwordReveal:disabled, QPushButton#passwordMoveUp:disabled, QPushButton#passwordMoveDown:disabled { qproperty-iconColor: $icon_disabled; }
QPushButton#passwordRemove { background: transparent; color: $text_primary; border: 1px solid $border_strong; border-radius: ${control_radius}px; padding: 0px 10px; min-height: 26px; }
QPushButton#passwordRemove:hover { background: $hover_bg; }
QPushButton#passwordRemove:pressed { background: $pressed_bg; }
QComboBox#themeSelector { background: $input_bg; color: $text_primary; border: 1px solid $input_border; border-radius: ${control_radius}px; padding: 0px 8px 0px 12px; }
QComboBox#themeSelector:hover { background: $input_bg; border: 1px solid $border_strong; }
QComboBox#themeSelector:focus, QComboBox#themeSelector:on { border: 1px solid $focus_border; }
QComboBox#themeSelector:disabled { color: $text_disabled; border: 1px solid $border; }
QComboBox#themeSelector::drop-down { border: none; width: 24px; subcontrol-origin: padding; subcontrol-position: top right; }
QComboBox#themeSelector QAbstractItemView#themeSelectorPopup { background: $card_bg; color: $text_primary; border: 1px solid $border_strong; border-radius: 6px; padding: 4px 0px; outline: none; selection-background-color: $card_bg; selection-color: $text_primary; }


QScrollBar:vertical { background: transparent; width: 10px; margin: 0px; }
QScrollBar::handle:vertical { background: $scroll_handle; border-radius: 4px; min-height: 32px; margin: 2px; }
QScrollBar::handle:vertical:hover { background: $scroll_handle_hover; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
"""
)


def build_stylesheet(tokens: ThemeTokens, metrics: Metrics) -> str:
    return _TEMPLATE.substitute({**asdict(metrics), **asdict(tokens)})
