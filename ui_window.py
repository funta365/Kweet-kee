"""Главное окно со своим заголовком.

Системный заголовок Windows не сочетается с темой, поэтому окно рисует
его само: название, вкладки-пилюли, рычажок темы и кнопки окна в одной
полосе.

Для Windows окно при этом остаётся настоящим: рамка WS_THICKFRAME
сохраняется, мы лишь сообщаем системе, что клиентская область занимает
всё окно (WM_NCCALCSIZE), и сами отвечаем, где заголовок, а где края
(WM_NCHITTEST). Поэтому работают перетаскивание, прилипание к краям
экрана и Win+стрелки, двойной щелчок для разворота, меню Alt+Пробел,
тень и скруглённые углы Windows 11.

На других системах заголовок остаётся системным, полоса с вкладками
показывается под ним.
"""

from __future__ import annotations

import ctypes
import logging
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QCursor, QIcon
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLabel,
                               QMainWindow, QToolButton, QWidget)

import theme
from ui_widgets import Tabs, ThemeSwitch, icon

log = logging.getLogger(__name__)

WINDOWS = sys.platform == "win32"

WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
HTCLIENT, HTCAPTION = 1, 2
HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT = 10, 11, 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
SWP_FRAMECHANGED_ONLY = 0x0020 | 0x0002 | 0x0001 | 0x0004
SM_CXSIZEFRAME, SM_CXPADDEDBORDER = 32, 92
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_BORDER_COLOR = 34

if WINDOWS:
    from ctypes import wintypes

    class MARGINS(ctypes.Structure):
        _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int),
                    ("top", ctypes.c_int), ("bottom", ctypes.c_int)]

    class NCCALCSIZE_PARAMS(ctypes.Structure):
        _fields_ = [("rgrc", wintypes.RECT * 3), ("lppos", ctypes.c_void_p)]

    _user32 = ctypes.windll.user32
    _dwm = ctypes.windll.dwmapi
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.IsZoomed.argtypes = [wintypes.HWND]


class TitleBar(QWidget):
    """Полоса заголовка: название, вкладки, рычажок темы, кнопки окна."""

    HEIGHT = 52

    def __init__(self, window: QMainWindow, subtitle: str, tabs: Tabs):
        super().__init__(window)
        self.window_ = window
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setFixedHeight(self.HEIGHT)

        row = QHBoxLayout(self)
        row.setContentsMargins(18, 0, 0 if WINDOWS else 16, 0)
        row.setSpacing(10)
        name = QLabel("Квит-ки")
        name.setProperty("role", "app-name")
        details = QLabel(subtitle)
        details.setProperty("role", "caption")
        row.addWidget(name)
        row.addWidget(details)
        row.addSpacing(20)
        row.addWidget(tabs.bar)
        row.addStretch(1)

        self.theme_switch = ThemeSwitch()
        row.addWidget(self.theme_switch)
        row.addSpacing(12)

        self.buttons: dict[str, QToolButton] = {}
        if WINDOWS:
            controls = QHBoxLayout()  # кнопки окна вплотную, как у Windows
            controls.setSpacing(0)
            row.addLayout(controls)
            for kind, tip, slot in (("minimize", "Свернуть", window.showMinimized),
                                    ("maximize", "Развернуть", self.toggle_maximized),
                                    ("close", "Закрыть", window.close)):
                button = QToolButton()
                button.setProperty("kind", "window-close" if kind == "close" else "window")
                button.setAutoRaise(True)
                button.setFixedSize(46, self.HEIGHT)
                button.setFocusPolicy(Qt.NoFocus)
                button.setToolTip(tip)
                button.clicked.connect(slot)
                controls.addWidget(button)
                self.buttons[kind] = button
        self.refresh_icons()
        theme.notifier.changed.connect(self.refresh_icons)

    def toggle_maximized(self) -> None:
        if self.window_.isMaximized():
            self.window_.showNormal()
        else:
            self.window_.showMaximized()

    def refresh_icons(self) -> None:
        maximized = self.window_.isMaximized()
        for kind, button in self.buttons.items():
            shape = "restore" if kind == "maximize" and maximized else kind
            current = icon(shape, theme.ON_SURFACE, 16)
            if kind == "close":  # на красной подложке крестик белый
                current.addPixmap(icon(shape, "#FFFFFF", 16).pixmap(QSize(16, 16)), QIcon.Active)
            button.setIcon(current)
            button.setIconSize(QSize(16, 16))
        if "maximize" in self.buttons:
            self.buttons["maximize"].setToolTip("Восстановить" if maximized else "Развернуть")

    def is_drag_area(self, pos) -> bool:
        """Тянуть окно можно за всё, кроме кнопок."""
        child = self.childAt(pos)
        while child is not None and child is not self:
            if isinstance(child, QAbstractButton):
                return False
            child = child.parentWidget()
        return True

    def mouseDoubleClickEvent(self, event) -> None:
        # На Windows двойной щелчок обрабатывает система (HTCAPTION).
        if not WINDOWS and event.button() == Qt.LeftButton:
            self.toggle_maximized()
        super().mouseDoubleClickEvent(event)


class FramelessWindow(QMainWindow):
    """QMainWindow без системного заголовка, но с поведением обычного окна."""

    BORDER = 6  # ширина невидимой полосы по краю, за которую тянут размер

    def __init__(self):
        super().__init__()
        self.title_bar: TitleBar | None = None
        self._hwnd = None
        if WINDOWS:
            self.setWindowFlags(self.windowFlags() | Qt.FramelessWindowHint)
            try:
                self._hwnd = int(self.winId())
                self._restore_frame()
            except (OSError, AttributeError) as e:
                log.warning("Не удалось настроить рамку окна: %s", e)
        theme.notifier.changed.connect(self._sync_dwm)

    def _restore_frame(self) -> None:
        """Возвращает рамку, которую Qt убирает у окна без заголовка.

        Без WS_THICKFRAME и WS_CAPTION Windows не даёт тянуть размер,
        прилипать к краям и сворачивать окно щелчком по панели задач.
        Однопиксельное продление рамки DWM возвращает тень.
        """
        hwnd = wintypes.HWND(self._hwnd)
        style = _user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        _user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style | WS_THICKFRAME | WS_CAPTION
                                  | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU)
        _dwm.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(MARGINS(1, 1, 1, 1)))
        _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED_ONLY)
        self._sync_dwm()

    def _sync_dwm(self) -> None:
        """Тень и тонкая рамка Windows 11 в цвет темы."""
        if not self._hwnd:
            return
        hwnd = wintypes.HWND(self._hwnd)
        dark = ctypes.c_int(1 if theme.DARK else 0)
        _dwm.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE,
                                   ctypes.byref(dark), ctypes.sizeof(dark))
        color = QColor(theme.OUTLINE_VARIANT)
        colorref = ctypes.c_uint(color.red() | color.green() << 8 | color.blue() << 16)
        # На Windows 10 атрибута нет, вызов просто вернёт ошибку.
        _dwm.DwmSetWindowAttribute(hwnd, DWMWA_BORDER_COLOR,
                                   ctypes.byref(colorref), ctypes.sizeof(colorref))

    def nativeEvent(self, event_type, message):
        if not self._hwnd or bytes(event_type) != b"windows_generic_MSG":
            return super().nativeEvent(event_type, message)
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_NCCALCSIZE and msg.wParam:
            if _user32.IsZoomed(msg.hWnd):
                # Развёрнутое окно Windows выносит за экран на толщину рамки.
                params = NCCALCSIZE_PARAMS.from_address(msg.lParam)
                frame = self._frame_thickness(msg.hWnd)
                rect = params.rgrc[0]
                rect.left += frame
                rect.top += frame
                rect.right -= frame
                rect.bottom -= frame
            return True, 0
        if msg.message == WM_NCHITTEST:
            return True, self._hit_test()
        return super().nativeEvent(event_type, message)

    @staticmethod
    def _frame_thickness(hwnd) -> int:
        dpi = _user32.GetDpiForWindow(hwnd)
        return (_user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)
                + _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi))

    def _hit_test(self) -> int:
        pos = self.mapFromGlobal(QCursor.pos())
        if not self.isMaximized():
            b = self.BORDER
            left, right = pos.x() < b, pos.x() >= self.width() - b
            top, bottom = pos.y() < b, pos.y() >= self.height() - b
            for hit, result in ((top and left, HTTOPLEFT), (top and right, HTTOPRIGHT),
                                (bottom and left, HTBOTTOMLEFT),
                                (bottom and right, HTBOTTOMRIGHT),
                                (left, HTLEFT), (right, HTRIGHT),
                                (top, HTTOP), (bottom, HTBOTTOM)):
                if hit:
                    return result
        bar = self.title_bar
        if bar is not None and bar.isVisible():
            local = bar.mapFrom(self, pos)
            if bar.rect().contains(local) and bar.is_drag_area(local):
                return HTCAPTION
        return HTCLIENT

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.WindowStateChange and self.title_bar is not None:
            self.title_bar.refresh_icons()
