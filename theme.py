"""Оформление интерфейса в духе Material 3.

Без библиотеки qt-material: она тянет свои шрифты и цвета и плохо
переживает сборку PyInstaller. Здесь роли цветов Material 3 и один QSS.

Цвета не заданы вручную, а строятся из акцентного цвета Windows: берём
его оттенок и раскладываем по светлоте, как тональная палитра Material
(светлота считается в CIELAB, поэтому тона ровные на любом акценте).
Насыщенность ограничена — смотреть на это восемь часов в день. Светлая
или тёмная тема тоже берётся из Windows и переключается на лету.
В config.json можно закрепить: "theme": "light" / "dark",
"accent": "#1F5B7A".

Зелёный остаётся только для денег, красный только для необратимого.

Кнопки по ролям Material: kind="primary" — заполненная, одна на экран;
"tonal" — частое второстепенное действие; без kind — контурная;
"text" и "danger" — текстовые; "chip" и "chip-add" — чипы пресетов.

Qt не рисует скругление, если радиус больше половины высоты, поэтому у
кнопок задана минимальная высота: радиус 18 требует высоты от 36.
"""

from __future__ import annotations

import logging
import math
import os
import sys
import tempfile

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

FALLBACK_ACCENT = "#1F5B7A"
PRIMARY_CHROMA = 42    # потолок насыщенности основного цвета
FONT = "Segoe UI"
SIZE = 10

# Текущие роли цветов. Значения ниже — светлая тема на запасном акценте,
# apply() перезаписывает их. Виджеты читают theme.X в момент отрисовки.
DARK = False
BACKGROUND = "#F3F5F8"
CARD = "#FFFFFF"
CONTAINER = "#ECEFF3"
ON_SURFACE = "#191C1F"
ON_SURFACE_VARIANT = "#454C53"
OUTLINE = "#737A81"
OUTLINE_VARIANT = "#C8CDD3"
PRIMARY = "#1F5B7A"
PRIMARY_HOVER = "#17465E"
ON_PRIMARY = "#FFFFFF"
PRIMARY_CONTAINER = "#CDE5F5"
PRIMARY_CONTAINER_HOVER = "#B9D9EE"
ON_PRIMARY_CONTAINER = "#062030"
SECONDARY_CONTAINER = "#D5E4EE"
SECONDARY_CONTAINER_HOVER = "#C6D8E4"
ON_SECONDARY_CONTAINER = "#0F1D26"
MONEY = "#1E7A44"
ERROR = "#B3261E"
WARN = "#7A5200"
WARN_CONTAINER = "#FFEFC7"

_GREEN = "#1E7A44"
_RED = "#B3261E"
_AMBER = "#7A5200"


class _Notifier(QObject):
    changed = Signal()


# Сигнал для виджетов с нарисованными иконками: им нужно перерисоваться.
notifier = _Notifier()


# --- тональная палитра ------------------------------------------------

_WHITE = (0.95047, 1.0, 1.08883)


def _linear(channel: float) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gamma(channel: float) -> float:
    c = channel * 12.92 if channel <= 0.0031308 else 1.055 * channel ** (1 / 2.4) - 0.055
    return c * 255


def _lch(hex_color: str) -> tuple[float, float, float]:
    r, g, b = (_linear(int(hex_color[i:i + 2], 16)) for i in (1, 3, 5))
    xyz = (0.4124 * r + 0.3576 * g + 0.1805 * b,
           0.2126 * r + 0.7152 * g + 0.0722 * b,
           0.0193 * r + 0.1192 * g + 0.9505 * b)

    def f(t: float) -> float:
        return t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116

    fx, fy, fz = (f(v / w) for v, w in zip(xyz, _WHITE))
    a, b_ = 500 * (fx - fy), 200 * (fy - fz)
    return 116 * fy - 16, math.hypot(a, b_), math.degrees(math.atan2(b_, a))


def _rgb(lightness: float, chroma: float, hue: float) -> tuple[float, float, float]:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))
    fy = (lightness + 16) / 116
    fx, fz = fy + a / 500, fy - b / 200

    def inv(t: float) -> float:
        return t ** 3 if t ** 3 > 216 / 24389 else (116 * t - 16) / (24389 / 27)

    x, y, z = (inv(v) * w for v, w in zip((fx, fy, fz), _WHITE))
    linear = (3.2406 * x - 1.5372 * y - 0.4986 * z,
              -0.9689 * x + 1.8758 * y + 0.0415 * z,
              0.0557 * x - 0.2040 * y + 1.0570 * z)
    return tuple(_gamma(max(0.0, c)) if c >= 0 else -1.0 for c in linear)


def tone(source: str, lightness: float, chroma: float | None = None,
         at_least: float = 0) -> str:
    """Цвет того же оттенка с заданной светлотой (0 — чёрный, 100 — белый).

    chroma — потолок насыщенности, at_least — пол. Пол нужен блёклым
    акцентам Windows (оливковый, серо-синий): без него акцент на
    интерфейсе почти не виден. Серый акцент не раскрашиваем — у него нет
    оттенка, который можно усилить.
    """
    _, source_chroma, hue = _lch(source)
    c = source_chroma if chroma is None else min(source_chroma, chroma)
    if source_chroma > 8:
        c = max(c, at_least if chroma is None else min(at_least, chroma))
    while True:
        rgb = _rgb(lightness, c, hue)
        if all(0 <= v <= 255.5 for v in rgb) or c <= 0:
            break
        c = max(0.0, c - 1)  # вне охвата sRGB — убавляем насыщенность
    return "#%02X%02X%02X" % tuple(round(min(255, max(0, v))) for v in rgb)


def roles(accent: str, dark: bool) -> dict[str, str]:
    """Роли цветов Material 3 из акцентного цвета."""
    def t(lightness: float, chroma: float | None = None, at_least: float = 0) -> str:
        return tone(accent, lightness, chroma, at_least)

    p = PRIMARY_CHROMA
    if not dark:
        return dict(
            BACKGROUND=t(96, 4), CARD="#FFFFFF", CONTAINER=t(93, 5),
            ON_SURFACE=t(10, 4), ON_SURFACE_VARIANT=t(30, 8),
            OUTLINE=t(50, 8), OUTLINE_VARIANT=t(82, 6),
            PRIMARY=t(40, p, 36), PRIMARY_HOVER=t(30, p, 36), ON_PRIMARY="#FFFFFF",
            PRIMARY_CONTAINER=t(90, p, 22), PRIMARY_CONTAINER_HOVER=t(85, p, 24),
            ON_PRIMARY_CONTAINER=t(10, p),
            SECONDARY_CONTAINER=t(90, 14), SECONDARY_CONTAINER_HOVER=t(85, 14),
            ON_SECONDARY_CONTAINER=t(10, 14),
            MONEY=tone(_GREEN, 40), ERROR=_RED,
            WARN=tone(_AMBER, 40), WARN_CONTAINER=tone(_AMBER, 94, 25),
        )
    # Тёмная тема на тёмно-сером, а не на почти чёрном: поверхности почти без
    # оттенка, зато акцент насыщеннее и заметнее.
    return dict(
        BACKGROUND=t(13, 2), CARD=t(18, 3), CONTAINER=t(25, 3),
        ON_SURFACE=t(92, 2), ON_SURFACE_VARIANT=t(78, 4),
        OUTLINE=t(58, 4), OUTLINE_VARIANT=t(34, 3),
        PRIMARY=t(80, 60, 44), PRIMARY_HOVER=t(88, 60, 36), ON_PRIMARY=t(15, 40),
        PRIMARY_CONTAINER=t(36, 50, 36), PRIMARY_CONTAINER_HOVER=t(42, 50, 38),
        ON_PRIMARY_CONTAINER=t(94, 30),
        SECONDARY_CONTAINER=t(30, 20), SECONDARY_CONTAINER_HOVER=t(36, 20),
        ON_SECONDARY_CONTAINER=t(92, 12),
        MONEY=tone(_GREEN, 80), ERROR="#F2B8B5",
        WARN=tone(_AMBER, 80), WARN_CONTAINER=tone(_AMBER, 28, 30),
    )


# --- Windows ----------------------------------------------------------

def _registry(path: str, name: str) -> int | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            return int(winreg.QueryValueEx(key, name)[0])
    except OSError:
        return None


def system_dark() -> bool:
    value = _registry(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                      "AppsUseLightTheme")
    if value is not None:
        return value == 0
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def system_accent() -> str | None:
    value = _registry(r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent",
                      "AccentColorMenu")
    if value is not None:  # в реестре порядок байтов ABGR
        return "#%02X%02X%02X" % (value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF)
    try:
        from PySide6.QtGui import QGuiApplication, QPalette
        color = QGuiApplication.palette().color(QPalette.Accent)
        return color.name() if color.isValid() else None
    except AttributeError:  # Qt без роли Accent
        return None


def _resolve(mode: str, accent: str) -> tuple[bool, str]:
    from PySide6.QtGui import QColor

    dark = system_dark() if mode == "system" else mode == "dark"
    source = system_accent() if accent == "system" else accent
    if not source or not QColor(source).isValid():
        if accent != "system":
            log.warning("Непонятный акцентный цвет %r, беру стандартный", accent)
        source = FALLBACK_ACCENT
    return dark, QColor(source).name().upper()


_settings = {"mode": "system", "accent": "system"}


def mode() -> str:
    """Выбранный режим: system, light или dark."""
    return _settings["mode"]


def apply(app, mode: str | None = None, accent: str | None = None) -> None:
    """Строит палитру и ставит стиль приложению.

    Без аргументов перестраивает с прежними настройками.
    """
    if mode is not None:
        _settings["mode"] = mode
    if accent is not None:
        _settings["accent"] = accent
    mode, accent = _settings["mode"], _settings["accent"]
    dark, source = _resolve(mode, accent)
    globals().update(roles(source, dark))
    globals()["DARK"] = dark
    try:  # Qt 6.8+: системные части окна тоже тёмные или светлые
        from PySide6.QtCore import Qt
        scheme = (Qt.ColorScheme.Unknown if mode == "system"
                  else Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        app.styleHints().setColorScheme(scheme)
    except AttributeError:
        pass
    app.setPalette(_palette())
    app.setStyleSheet(build_qss())
    notifier.changed.emit()


def follow_system(app) -> None:
    """Раз в пару секунд сверяется с Windows и перекрашивает при смене.

    Сигналы Qt о смене темы приходят не во всех версиях, а про акцентный
    цвет не приходят вовсе, поэтому проще спросить реестр. Режим берётся
    текущий: переключили рычажок на «тёмная» — системная смена не мешает.
    """
    state = {"key": _resolve(_settings["mode"], _settings["accent"])}

    def check() -> None:
        if _settings["mode"] != "system" and _settings["accent"] != "system":
            return
        key = _resolve(_settings["mode"], _settings["accent"])
        if key != state["key"]:
            state["key"] = key
            apply(app)

    timer = QTimer(app)
    timer.timeout.connect(check)
    timer.start(2000)


def _palette():
    """Палитра для того, что рисуется без QSS: подсказки, системные окна."""
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    for role, color in (
        (QPalette.Window, BACKGROUND), (QPalette.WindowText, ON_SURFACE),
        (QPalette.Base, CARD), (QPalette.AlternateBase, CONTAINER),
        (QPalette.Text, ON_SURFACE), (QPalette.Button, CARD),
        (QPalette.ButtonText, ON_SURFACE), (QPalette.BrightText, ERROR),
        (QPalette.Highlight, PRIMARY_CONTAINER),
        (QPalette.HighlightedText, ON_PRIMARY_CONTAINER),
        (QPalette.ToolTipBase, ON_SURFACE), (QPalette.ToolTipText, BACKGROUND),
        (QPalette.PlaceholderText, OUTLINE), (QPalette.Link, PRIMARY),
        (QPalette.Light, CARD), (QPalette.Midlight, CONTAINER),
        (QPalette.Mid, OUTLINE_VARIANT), (QPalette.Dark, OUTLINE),
        (QPalette.Shadow, "#000000"),
    ):
        p.setColor(role, QColor(color))
    if hasattr(QPalette, "Accent"):
        p.setColor(QPalette.Accent, QColor(PRIMARY))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(OUTLINE))
    return p


# --- QSS --------------------------------------------------------------

QSS_TEMPLATE = """
QWidget {{
    color: {ON_SURFACE};
    font-family: "{FONT}";
    font-size: {SIZE}pt;
}}
QMainWindow {{ background: {BACKGROUND}; }}
QDialog {{ background: {CARD}; }}

QTabWidget::pane {{ border: none; background: {BACKGROUND}; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent;
    color: {ON_SURFACE_VARIANT};
    padding: 12px 24px;
    border: none;
    border-bottom: 3px solid transparent;
    font-weight: 600;
}}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom-color: {PRIMARY}; }}
QTabBar::tab:hover:!selected {{ color: {ON_SURFACE}; background: {CONTAINER}; }}

/* Свой заголовок окна: название, вкладки-пилюли, рычажок, кнопки окна. */
QWidget#titleBar {{ background: {BACKGROUND}; }}
QLabel[role="app-name"] {{ font-size: 10.5pt; font-weight: 700; color: {ON_SURFACE}; }}
QWidget#pillBar {{ background: {CONTAINER}; border-radius: 18px; }}
QPushButton[kind="pill"] {{
    background: transparent;
    border: none;
    border-radius: 14px;
    padding: 5px 18px;
    min-height: 18px;
    color: {ON_SURFACE_VARIANT};
    font-weight: 600;
}}
QPushButton[kind="pill"]:hover {{ background: rgba({ON_SURFACE_RGB}, 0.07); color: {ON_SURFACE}; }}
QPushButton[kind="pill"]:checked {{ background: {PRIMARY}; color: {ON_PRIMARY}; }}
QToolButton[kind="window"], QToolButton[kind="window-close"] {{
    background: transparent;
    border: none;
    border-radius: 0;
    padding: 0;
}}
QToolButton[kind="window"]:hover {{ background: rgba({ON_SURFACE_RGB}, 0.08); }}
QToolButton[kind="window"]:pressed {{ background: rgba({ON_SURFACE_RGB}, 0.14); }}
QToolButton[kind="window-close"]:hover {{ background: #C42B1C; }}
QToolButton[kind="window-close"]:pressed {{ background: #A32A1E; }}

/* Карточка: заголовок внутри, как у Material. */
QGroupBox {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 16px;
    margin-top: 0;
    padding: 38px 16px 14px 16px;
    font-size: 11pt;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 18px;
    top: 11px;
    color: {ON_SURFACE};
}}
QGroupBox QWidget {{ font-size: {SIZE}pt; font-weight: 400; }}
/* Карточка, в которой сейчас курсор: видно, на каком шаге оформление. */
QGroupBox[active="1"] {{ border-color: {PRIMARY}; }}
QGroupBox[active="1"]::title {{ color: {PRIMARY}; }}
/* Карточка со своей шапкой (заголовок и итог в одной строке). */
QGroupBox[compact="1"] {{ padding-top: 10px; }}
QLabel[role="cardtitle"] {{ font-size: 11pt; font-weight: 600; color: {ON_SURFACE}; }}
QLabel[hint="1"] {{ font-size: 9pt; }}
QGroupBox[active="1"] QLabel[role="cardtitle"] {{ color: {PRIMARY}; }}
/* Форма создания в прокрутке: фон не перекрашиваем. */
QScrollArea#formScroll, QWidget#formPage {{ background: transparent; border: none; }}

QLineEdit, QComboBox {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 8px;
    padding: 7px 12px;
    min-height: 20px;
    color: {ON_SURFACE};
    selection-background-color: {PRIMARY_CONTAINER};
    selection-color: {ON_PRIMARY_CONTAINER};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: {OUTLINE}; }}
QLineEdit:focus, QComboBox:focus, QComboBox:on {{
    border: 2px solid {PRIMARY};
    padding: 6px 11px;
}}
QLineEdit:disabled, QComboBox:disabled {{
    background: {CONTAINER};
    border-color: {CONTAINER};
    color: {OUTLINE};
}}
QLineEdit[hint="1"] {{
    background: {WARN_CONTAINER};
    border: 2px solid {WARN};
    padding: 6px 11px;
}}
QLineEdit[error="1"] {{
    border: 2px solid {ERROR};
    padding: 6px 11px;
}}
/* Со своим стилем Qt не рисует стрелку списка, её картинка рисуется в файл. */
QComboBox::drop-down {{
    border: none;
    width: 26px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox::down-arrow {{
    image: url("{ARROW}");
    width: 9px;
    height: 6px;
    margin-right: 10px;
}}
/* Выпадающие списки: пункт под мышью и под стрелками подсвечен. */
QComboBox QAbstractItemView, QListWidget#searchPopup {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 4px;
    color: {ON_SURFACE};
    outline: none;
    padding: 4px;
}}
QListWidget#searchPopup QWidget {{ background: {CARD}; }}
QComboBox QAbstractItemView::item {{
    min-height: 32px;
    padding: 0 10px;
    border-radius: 6px;
}}
QComboBox QAbstractItemView::item:hover {{ background: {CONTAINER}; }}
QComboBox QAbstractItemView::item:selected {{
    background: {PRIMARY_CONTAINER};
    color: {ON_PRIMARY_CONTAINER};
}}

QPushButton {{
    background: transparent;
    color: {PRIMARY};
    border: 1px solid {OUTLINE};
    border-radius: 18px;
    padding: 8px 20px;
    min-height: 20px;
    font-weight: 600;
}}
QPushButton:hover {{ background: rgba({PRIMARY_RGB}, 0.08); }}
QPushButton:pressed {{ background: rgba({PRIMARY_RGB}, 0.16); }}
QPushButton:focus {{ border: 2px solid {PRIMARY}; padding: 7px 19px; }}
QPushButton:disabled {{
    color: rgba({ON_SURFACE_RGB}, 0.38);
    border-color: rgba({ON_SURFACE_RGB}, 0.12);
    background: transparent;
}}
QPushButton[kind="primary"] {{
    background: {PRIMARY};
    color: {ON_PRIMARY};
    border: none;
    padding: 9px 24px;
}}
QPushButton[kind="primary"]:hover {{ background: {PRIMARY_HOVER}; }}
QPushButton[kind="primary"]:focus {{
    border: 2px solid {ON_PRIMARY_CONTAINER};
    padding: 7px 22px;
}}
QPushButton[kind="primary"]:disabled {{
    background: rgba({ON_SURFACE_RGB}, 0.12);
    color: rgba({ON_SURFACE_RGB}, 0.38);
}}
QPushButton[kind="tonal"] {{
    background: {PRIMARY_CONTAINER};
    color: {ON_PRIMARY_CONTAINER};
    border: none;
    padding: 9px 20px;
}}
QPushButton[kind="tonal"]:hover {{ background: {PRIMARY_CONTAINER_HOVER}; }}
QPushButton[kind="text"], QPushButton[kind="danger"] {{
    border: none;
    padding: 9px 14px;
}}
QPushButton[kind="danger"] {{ color: {ERROR}; }}
QPushButton[kind="danger"]:hover {{ background: rgba({ERROR_RGB}, 0.10); }}
QPushButton[kind="text"]:focus, QPushButton[kind="danger"]:focus,
QPushButton[kind="tonal"]:focus {{
    border: 2px solid {PRIMARY};
    padding: 7px 12px;
}}

QPushButton[kind="chip"], QPushButton[kind="chip-add"] {{
    background: {CARD};
    color: {ON_SURFACE_VARIANT};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 8px;
    padding: 6px 14px;
    min-height: 18px;
    font-weight: 500;
}}
QPushButton[kind="chip"]:hover, QPushButton[kind="chip-add"]:hover {{
    background: {CONTAINER};
}}
QPushButton[kind="chip"]:checked {{
    background: {PRIMARY_CONTAINER};
    border-color: {PRIMARY};
    color: {ON_PRIMARY_CONTAINER};
    font-weight: 600;
}}
QPushButton[kind="chip-add"] {{
    border-style: dashed;
    color: {PRIMARY};
}}
QPushButton[kind="chip-add"]:disabled {{
    color: rgba({ON_SURFACE_RGB}, 0.38);
    background: transparent;
}}

QTableWidget {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 12px;
    gridline-color: transparent;
    color: {ON_SURFACE};
    outline: none;
}}
QTableWidget::item {{ padding: 0 8px; border-bottom: 1px solid {CONTAINER}; }}
QTableWidget::item:hover {{ background: {CONTAINER}; }}
QTableWidget::item:selected {{
    background: {PRIMARY_CONTAINER};
    color: {ON_PRIMARY_CONTAINER};
}}
/* Прозрачная шапка не закрашивает скруглённые углы рамки таблицы. */
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{
    background: transparent;
    color: {ON_SURFACE_VARIANT};
    border: none;
    border-bottom: 1px solid {OUTLINE_VARIANT};
    padding: 10px 8px;
    font-weight: 600;
}}
QTableCornerButton::section {{ background: transparent; border: none; }}

QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 2px solid {ON_SURFACE_VARIANT};
    border-radius: 3px;
    background: {CARD};
}}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
    image: url("{CHECK}");
}}

QMenu {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 8px 28px 8px 14px;
    border-radius: 6px;
    background: transparent;
    color: {ON_SURFACE};
}}
QMenu::item:selected {{ background: {PRIMARY_CONTAINER}; color: {ON_PRIMARY_CONTAINER}; }}
QMenu::separator {{ height: 1px; background: {OUTLINE_VARIANT}; margin: 4px 6px; }}

/* Плашка режима правки квитанции. */
QFrame#editBanner {{
    background: {WARN_CONTAINER};
    border: 1px solid {WARN};
    border-radius: 12px;
}}
QLabel[role="banner"] {{ color: {ON_SURFACE}; font-weight: 600; }}

/* Всплывающая карточка с календарём. */
QFrame#popupCard {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 16px;
}}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {CARD}; }}
QCalendarWidget QToolButton {{
    background: transparent;
    border: none;
    border-radius: 14px;
    padding: 5px 10px;
    color: {ON_SURFACE};
    font-weight: 600;
}}
QCalendarWidget QToolButton:hover {{ background: {CONTAINER}; }}
QCalendarWidget QToolButton::menu-indicator {{ image: none; width: 0; }}
QCalendarWidget QSpinBox {{
    background: {CARD};
    border: 1px solid {OUTLINE_VARIANT};
    border-radius: 6px;
    padding: 2px 6px;
}}
QCalendarWidget QAbstractItemView {{
    background: {CARD};
    border: none;
    outline: none;
    selection-background-color: transparent;
    selection-color: {ON_SURFACE};
}}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: {OUTLINE_VARIANT};
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QLabel {{ background: transparent; }}
QLabel[role="field"] {{ color: {ON_SURFACE_VARIANT}; }}
QLabel[role="title"] {{ font-size: 12pt; font-weight: 600; }}
QLabel[role="headline"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="total"] {{ font-size: 16pt; font-weight: 600; }}
QLabel[role="money"] {{ color: {MONEY}; font-weight: 600; }}
QLabel[role="debt"] {{ color: {ERROR}; font-weight: 600; }}
QLabel[role="muted"] {{ color: {ON_SURFACE_VARIANT}; }}
QLabel[role="caption"] {{ color: {OUTLINE}; font-size: 9pt; }}
QLabel[role="warn"] {{ color: {WARN}; font-weight: 600; }}
QLabel[role="error"] {{ color: {ERROR}; }}

QStatusBar {{
    background: {CARD};
    border-top: 1px solid {OUTLINE_VARIANT};
    color: {ON_SURFACE_VARIANT};
}}
QToolTip {{
    background: {ON_SURFACE};
    color: {BACKGROUND};
    border: none;
    padding: 6px 8px;
}}
"""


def _rgb_text(hex_color: str) -> str:
    return ", ".join(str(int(hex_color[i:i + 2], 16)) for i in (1, 3, 5))


def _draw(name: str, size: tuple[int, int], paint) -> str:
    """Рисует картинку для QSS во временный файл.

    В Qt нет встроенных иконок, доступных из стиля, поэтому проще
    нарисовать самому. В имени файла цвет: Qt кэширует картинки по пути,
    и без этого при смене темы осталась бы старая. Путь в QSS через «/».
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPainter, QPixmap

    path = os.path.join(tempfile.gettempdir(), name)
    pixmap = QPixmap(*size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    paint(painter)
    painter.end()
    pixmap.save(path, "PNG")
    return path.replace("\\", "/")


def _arrow(painter) -> None:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPolygonF

    painter.setBrush(QColor(ON_SURFACE_VARIANT))
    painter.setPen(Qt.NoPen)
    painter.drawPolygon(QPolygonF([QPointF(2, 3), QPointF(16, 3), QPointF(9, 10)]))


def _check(painter) -> None:
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPen

    pen = QPen(QColor(ON_PRIMARY), 2.4)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline([QPointF(3.5, 8.5), QPointF(6.8, 11.8), QPointF(12.5, 4.5)])


def build_qss() -> str:
    """Собирает стиль из текущих ролей. Вызывать после создания QApplication."""
    colors = {name: value for name, value in globals().items()
              if name.isupper() and isinstance(value, (str, int))}
    return QSS_TEMPLATE.format(
        **colors,
        PRIMARY_RGB=_rgb_text(PRIMARY),
        ON_SURFACE_RGB=_rgb_text(ON_SURFACE),
        ERROR_RGB=_rgb_text(ERROR),
        ARROW=_draw(f"kvitki_arrow_{ON_SURFACE_VARIANT[1:]}.png", (18, 12), _arrow),
        CHECK=_draw(f"kvitki_check_{ON_PRIMARY[1:]}.png", (16, 16), _check),
    )
