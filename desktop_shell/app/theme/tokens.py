"""Teams-inspired design tokens; QSS and painted widgets read sizes and colors from here."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Metrics:
    font_family: str = "Segoe UI"
    font_size: int = 13
    font_size_caption: int = 11
    font_size_heading: int = 14
    font_size_title: int = 24
    title_bar_height: int = 48
    title_control_width: int = 46
    title_control_height: int = 32
    title_action_size: int = 32
    history_button_size: int = 28
    history_icon_size: int = 16
    window_control_icon_size: int = 14
    search_min_width: int = 220
    search_max_width: int = 440
    search_height: int = 30
    app_bar_width: int = 48
    app_bar_animation_ms: int = 160
    app_bar_item_height: int = 44
    app_bar_item_gap: int = 4
    app_bar_icon_size: int = 20
    app_bar_indicator_height: int = 20
    app_bar_indicator_width: int = 3
    app_bar_item_height_with_label: int = 54
    app_bar_icon_size_with_label: int = 18
    app_bar_label_font_px: int = 9
    app_bar_label_height: int = 12
    app_bar_icon_label_spacing: int = 2
    app_bar_horizontal_padding: int = 3
    nav_default_width: int = 264
    nav_min_width: int = 200
    nav_max_width: int = 360
    nav_collapsed_rail_width: int = 12
    nav_resize_handle_width: int = 6
    nav_collapse_delay_ms: int = 300
    navigation_item_height: int = 32
    navigation_icon_size: int = 16
    content_padding: int = 32
    card_radius: int = 8
    control_radius: int = 4
    surface_radius: int = 6
    resize_margin: int = 6
    window_min_width: int = 880
    window_min_height: int = 560
    window_width: int = 1280
    window_height: int = 800
    window_radius: int = 7
    window_border_width: int = 1
    account_button_size: int = 32
    account_button_radius: int = 16
    account_avatar_size: int = 48
    account_avatar_radius: int = 24
    account_flyout_width: int = 320
    account_flyout_padding: int = 16
    tray_menu_min_width: int = 150
    tray_menu_item_padding_x: int = 16
    tray_menu_item_padding_y: int = 11
    tray_menu_padding: int = 4


METRICS = Metrics()


@dataclass(frozen=True, slots=True)
class ThemeTokens:
    name: str
    title_bar_bg: str
    rail_bg: str
    nav_bg: str
    content_bg: str
    card_bg: str
    card_hover_bg: str
    border: str
    border_strong: str
    input_bg: str
    input_focus_bg: str
    input_border: str
    text_primary: str
    text_secondary: str
    text_muted: str
    hover_bg: str
    pressed_bg: str
    selected_bg: str
    accent: str
    accent_text: str
    danger: str
    danger_pressed: str
    icon: str
    icon_muted: str
    icon_disabled: str
    scroll_handle: str
    scroll_handle_hover: str
    text_disabled: str = "#b5b5b5"
    separator: str = "#e1e1e1"
    toggle_thumb: str = "#ffffff"
    toggle_off: str = "#8a8a8a"
    focus_border: str = "#6b5bd6"
    accent_hover: str = "#5b4cc6"
    accent_pressed: str = "#4d3fb3"


DARK_TOKENS = ThemeTokens(
    name="dark",
    title_bar_bg="#1f1f1f",
    rail_bg="#1b1b1b",
    nav_bg="#292929",
    content_bg="#1f1f1f",
    card_bg="#292929",
    card_hover_bg="#2f2f2f",
    border="#383838",
    border_strong="#4a4a4a",
    input_bg="#2d2d2d",
    input_focus_bg="#333333",
    input_border="#3d3d3d",
    text_primary="#ffffff",
    text_secondary="#d6d6d6",
    text_muted="#adadad",
    hover_bg="#333333",
    pressed_bg="#444444",
    selected_bg="#3d3d3d",
    accent="#9b8cf0",
    accent_text="#ffffff",
    danger="#c42b1c",
    danger_pressed="#a52a1d",
    icon="#d6d6d6",
    icon_muted="#adadad",
    icon_disabled="#5c5c5c",
    scroll_handle="#4a4a4a",
    scroll_handle_hover="#5c5c5c",
    text_disabled="#5c5c5c",
    separator="#383838",
    toggle_thumb="#ffffff",
    toggle_off="#4a4a4a",
    focus_border="#9b8cf0",
    accent_hover="#ab9cf7",
    accent_pressed="#8576e0",
)

LIGHT_TOKENS = ThemeTokens(
    name="light",
    title_bar_bg="#edf2f5",
    rail_bg="#ebf0f3",
    nav_bg="#f5f6f7",
    content_bg="#ffffff",
    card_bg="#ffffff",
    card_hover_bg="#fafafa",
    border="#d1d1d1",
    border_strong="#c2c2c2",
    input_bg="#ffffff",
    input_focus_bg="#ffffff",
    input_border="#d1d1d1",
    text_primary="#242424",
    text_secondary="#616161",
    text_muted="#616161",
    hover_bg="#f0f0f0",
    pressed_bg="#e4e4e4",
    selected_bg="#ffffff",
    accent="#6b5bd6",
    accent_text="#ffffff",
    danger="#c42b1c",
    danger_pressed="#a52a1d",
    icon="#424242",
    icon_muted="#616161",
    icon_disabled="#b5b5b5",
    scroll_handle="#c8c8c8",
    scroll_handle_hover="#a8a8a8",
    text_disabled="#b5b5b5",
    separator="#e1e1e1",
    toggle_thumb="#ffffff",
    toggle_off="#8a8a8a",
    focus_border="#6b5bd6",
)
