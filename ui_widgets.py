"""Элементы интерфейса в духе Material 3, которых нет в Qt.

Здесь только виджеты, про квитанции они не знают: чипы, раскладка с
переносом строк, список с поиском, календарь с заметным выбранным днём
и поле срока готовности с пресетами.

Цвета берутся из theme в момент отрисовки, поэтому смена светлой и
тёмной темы подхватывается без пересоздания виджетов.
"""

from __future__ import annotations

from datetime import datetime, time

from PySide6.QtCore import (QDate, QEasingCurve, QEvent, QLocale, QObject,
                            QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QFont, QIcon, QKeySequence, QPainter,
                           QPainterPath, QPen, QPixmap, QShortcut,
                           QTextCharFormat)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QCalendarWidget, QComboBox,
    QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QPushButton, QStackedWidget,
    QSizePolicy, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

import dates
import theme
from offices import OfficeCalendar
from presets import DatePreset


def repolish(widget: QWidget) -> None:
    """После смены свойства, от которого зависит QSS."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_role(label: QLabel, role: str) -> None:
    if label.property("role") != role:
        label.setProperty("role", role)
        repolish(label)


class HintLabel(QLabel):
    """Подсказка в шапке карточки с постоянным местом.

    Место занято всегда, поэтому появление подсказки не меняет высоту
    формы: раньше подсказка вставала отдельной строкой, форма дёргалась и
    уезжала в прокрутку. До двух строк мелким шрифтом; ширину берёт из
    свободного места строки и не раздвигает соседей.
    """

    def __init__(self, align=Qt.AlignRight):
        super().__init__()
        self.setWordWrap(True)
        self.setProperty("hint", "1")
        self.setAlignment(align | Qt.AlignVCenter)
        self.setFixedHeight(30)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)


def field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("role", "field")
    return label


def icon(kind: str, color: str | None = None, size: int = 20) -> QIcon:
    """Контурные иконки в стиле Material Symbols, рисуются на лету."""
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    # Кнопки окна тонкие, как у Windows; остальные иконки плотнее.
    thin = kind in ("minimize", "maximize", "restore", "close")
    pen = QPen(QColor(color or theme.ON_SURFACE_VARIANT), 1.0 if thin else 1.7)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    s = size
    if kind == "minimize":
        painter.drawLine(QPointF(3.5, s / 2), QPointF(s - 3.5, s / 2))
    elif kind == "maximize":
        painter.drawRoundedRect(QRectF(3.5, 3.5, s - 7, s - 7), 1.5, 1.5)
    elif kind == "restore":
        painter.drawRoundedRect(QRectF(3.5, 5.5, s - 9, s - 9), 1.5, 1.5)
        painter.drawPolyline([QPointF(5.5, 3.5), QPointF(s - 3.5, 3.5), QPointF(s - 3.5, s - 5.5)])
    elif kind == "close":
        painter.drawLine(QPointF(4, 4), QPointF(s - 4, s - 4))
        painter.drawLine(QPointF(s - 4, 4), QPointF(4, s - 4))
    elif kind == "folder":
        painter.drawRoundedRect(QRectF(2.5, 6, s - 5, s - 9.5), 2, 2)
        painter.drawPolyline([QPointF(2.5, 8), QPointF(2.5, 4.5), QPointF(7.5, 4.5),
                              QPointF(9.5, 6)])
    elif kind == "calendar":
        painter.drawRoundedRect(QRectF(3.5, 5, s - 7, s - 8.5), 2.5, 2.5)
        painter.drawLine(QPointF(3.5, 9), QPointF(s - 3.5, 9))
        painter.drawLine(QPointF(7, 3), QPointF(7, 6.5))
        painter.drawLine(QPointF(s - 7, 3), QPointF(s - 7, 6.5))
    elif kind == "left":
        painter.drawPolyline([QPointF(12, 5), QPointF(7, 10), QPointF(12, 15)])
    elif kind == "right":
        painter.drawPolyline([QPointF(8, 5), QPointF(13, 10), QPointF(8, 15)])
    painter.end()
    return QIcon(pixmap)


class FlowLayout(QLayout):
    """Элементы в строку с переносом, когда не помещаются."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 8):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def clear(self) -> None:
        while self._items:
            widget = self._items.pop().widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, apply: bool) -> int:
        """Раскладывает по строкам, элементы в строке выровнены по центру."""
        lines: list[list] = [[]]
        x = 0
        for item in self._items:
            if item.isEmpty():
                continue
            width = item.sizeHint().width()
            if lines[-1] and x + width > rect.width():
                lines.append([])
                x = 0
            lines[-1].append(item)
            x += width + self._spacing
        y = rect.y()
        for line in lines:
            height = max((item.sizeHint().height() for item in line), default=0)
            x = rect.x()
            for item in line:
                hint = item.sizeHint()
                if apply:
                    item.setGeometry(QRect(QPoint(x, y + (height - hint.height()) // 2), hint))
                x += hint.width() + self._spacing
            y += height + self._spacing
        return max(0, y - self._spacing - rect.y())


class Chip(QPushButton):
    """Чип Material. Фокус не забирает: курсор остаётся в поле ввода."""

    menuRequested = Signal(QPoint)

    def __init__(self, text: str, checkable: bool = True, add: bool = False):
        super().__init__(text)
        self.setProperty("kind", "chip-add" if add else "chip")
        self.setCheckable(checkable)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda point: self.menuRequested.emit(self.mapToGlobal(point)))


class Tabs(QObject):
    """Вкладки-пилюли: полоса кнопок (bar) и стопка страниц (stack).

    Полоса и страницы — отдельные виджеты, чтобы полосу можно было
    поставить в заголовок окна. Ctrl+Tab листает вкладки (см. main.py).
    """

    currentChanged = Signal(int)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.bar = QWidget()
        self.bar.setObjectName("pillBar")
        self.bar.setAttribute(Qt.WA_StyledBackground)
        self.bar.setFixedHeight(36)  # радиус 18 в QSS — ровно половина высоты
        self._row = QHBoxLayout(self.bar)
        self._row.setContentsMargins(4, 4, 4, 4)
        self._row.setSpacing(2)
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(self.setCurrentIndex)

    def addTab(self, widget: QWidget, text: str) -> int:
        index = self.stack.addWidget(widget)
        button = QPushButton(text)
        button.setProperty("kind", "pill")
        button.setCheckable(True)
        button.setFocusPolicy(Qt.NoFocus)
        button.setCursor(Qt.PointingHandCursor)
        self.group.addButton(button, index)
        self._row.addWidget(button)
        if index == 0:
            button.setChecked(True)
        return index

    def count(self) -> int:
        return self.stack.count()

    def currentIndex(self) -> int:
        return self.stack.currentIndex()

    def widget(self, index: int) -> QWidget:
        return self.stack.widget(index)

    def setCurrentIndex(self, index: int) -> None:
        if not 0 <= index < self.count():
            return
        self.group.button(index).setChecked(True)
        if index != self.stack.currentIndex():
            self.stack.setCurrentIndex(index)
            self.currentChanged.emit(index)

    def setCurrentWidget(self, widget: QWidget) -> None:
        self.setCurrentIndex(self.stack.indexOf(widget))

    def step(self, delta: int) -> None:
        self.setCurrentIndex((self.currentIndex() + delta) % self.count())


class ThemeSwitch(QAbstractButton):
    """Рычажок темы Material 3: выключен — светлая (солнце), включён — тёмная (луна).

    Щелчок закрепляет тему, правая кнопка возвращает «как в Windows».
    """

    modeRequested = Signal(str)   # light, dark, system

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(40, 22)
        self._pos = 0.0
        self._hover = False
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(160)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self._animation.valueChanged.connect(self._moved)
        self.toggled.connect(self._animate)
        self.clicked.connect(lambda: self.modeRequested.emit("dark" if self.isChecked() else "light"))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        theme.notifier.changed.connect(self.sync)
        self.sync()

    def sync(self) -> None:
        """Положение по текущей теме, без сигналов и анимации."""
        self.setToolTip(("Тёмная тема" if theme.DARK else "Светлая тема")
                        + (" · как в Windows" if theme.mode() == "system" else "")
                        + "\nПравая кнопка — как в Windows")
        if self.isChecked() == theme.DARK:
            self.update()
            return
        self.blockSignals(True)
        self.setChecked(theme.DARK)
        self.blockSignals(False)
        self._animation.stop()
        self._pos = 1.0 if theme.DARK else 0.0
        self.update()

    def _menu(self, point: QPoint) -> None:
        menu = QMenu(self)
        action = menu.addAction("Как в Windows", lambda: self.modeRequested.emit("system"))
        action.setCheckable(True)
        action.setChecked(theme.mode() == "system")
        menu.addAction("Светлая", lambda: self.modeRequested.emit("light"))
        menu.addAction("Тёмная", lambda: self.modeRequested.emit("dark"))
        menu.exec(self.mapToGlobal(point))

    def _animate(self, checked: bool) -> None:
        self._animation.stop()
        self._animation.setStartValue(self._pos)
        self._animation.setEndValue(1.0 if checked else 0.0)
        self._animation.start()

    def _moved(self, value) -> None:
        self._pos = float(value)
        self.update()

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(40, 22)

    def paintEvent(self, event) -> None:
        """Маленький и тихий: тонкая дорожка, бегунок со значком внутри.

        Включённый — приглушённый акцент (PRIMARY_CONTAINER), а не
        залитый PRIMARY: рычажок не должен спорить с вкладками.
        """
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        track = QRectF(1, 1, self.width() - 2, self.height() - 2)
        if on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.PRIMARY_CONTAINER))
        else:
            painter.setPen(QPen(QColor(theme.OUTLINE_VARIANT), 1.2))
            painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)

        # Бегунок чуть растёт при включении и при наведении, как в Material 3.
        diameter = 14 + 2 * self._pos + (1 if self._hover else 0)
        travel = self.width() - 6 - 16
        center = QPointF(3 + 8 + travel * self._pos, self.height() / 2)
        thumb = QRectF(0, 0, diameter, diameter)
        thumb.moveCenter(center)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(theme.PRIMARY if on else theme.OUTLINE))
        painter.drawEllipse(thumb)

        glyph = QColor(theme.PRIMARY_CONTAINER if on else theme.BACKGROUND)
        painter.setBrush(glyph)
        if self._pos > 0.5:
            moon = QPainterPath()
            moon.addEllipse(QRectF(center.x() - 3.5, center.y() - 3.5, 7, 7))
            cut = QPainterPath()
            cut.addEllipse(QRectF(center.x() - 1.2, center.y() - 5, 7, 7))
            painter.drawPath(moon.subtracted(cut))
        else:
            painter.drawEllipse(QRectF(center.x() - 1.8, center.y() - 1.8, 3.6, 3.6))
            pen = QPen(glyph, 1.0)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            for step in range(8):
                painter.save()
                painter.translate(center)
                painter.rotate(step * 45)
                painter.drawLine(QPointF(0, 3.0), QPointF(0, 4.2))
                painter.restore()


class Select(QComboBox):
    """Обычный выпадающий список с подсветкой пункта под курсором.

    Стандартный делегат списка рисует пункты стилем меню и не слушает
    QSS, из-за чего наведение было не видно.
    """

    def __init__(self, items=(), parent: QWidget | None = None):
        super().__init__(parent)
        self.setItemDelegate(QStyledItemDelegate(self))
        self.view().setMouseTracking(True)
        self.addItems(list(items))


# --- список с поиском ---------------------------------------------------

class _OptionDelegate(QStyledItemDelegate):
    """Пункт: название слева, код справа приглушённым цветом."""

    HEIGHT = 34

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect.adjusted(2, 1, -2, -1))
        selected = index.row() == index.model().property("current_row")
        if selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.PRIMARY_CONTAINER))
            painter.drawRoundedRect(rect, 6, 6)
        text_rect = option.rect.adjusted(12, 0, -12, 0)
        code = index.data(Qt.UserRole + 1)
        metrics = painter.fontMetrics()
        room = text_rect.width() - (metrics.horizontalAdvance(code) + 12 if code else 0)
        title = metrics.elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, room)
        painter.setPen(QColor(theme.ON_PRIMARY_CONTAINER if selected else theme.ON_SURFACE))
        painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, title)
        if code:
            painter.setPen(QColor(theme.ON_SURFACE_VARIANT))
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignRight, code)
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), self.HEIGHT)


class SearchSelect(QLineEdit):
    """Поле с поиском по списку.

    В поле видно понятное название («Узбекский»), в квитанцию уходит
    значение («UZ»). Поиск по подстроке в названии и в коде: «уз», «uz».
    Пункт может нести и сокращения для поиска: («Свидетельство о рождении»,
    «Свидетельство о рождении», («СОР»,)) находится по «сор».
    При входе в поле список раскрывается целиком, при наборе фильтруется.
    ↑/↓ двигают выделение, Enter берёт выделенное и переводит к следующему
    полю, Escape закрывает список, мышью — щелчок по пункту.

    strict=True: значение обязано быть из списка (языки). Иначе годится
    любой текст (документ, которого нет в прайсе).

    Список — отдельное окно без фокуса: курсор остаётся в поле, и набор
    не прерывается.
    """

    valueChanged = Signal(str)
    MAX_ROWS = 8

    def __init__(self, items=(), strict: bool = False, placeholder: str = ""):
        super().__init__()
        self.strict = strict
        self._items: list[tuple[str, str]] = []   # (значение, название)
        self._aliases: dict[str, tuple[str, ...]] = {}  # значение: сокращения
        self._value = ""
        self._typed = False       # набирали текст после входа в поле
        self._navigated = False   # двигали выделение стрелками
        self.setPlaceholderText(placeholder)

        self.popup = QListWidget()
        self.popup.setObjectName("searchPopup")
        self.popup.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint
                                  | Qt.WindowDoesNotAcceptFocus)
        # Без прозрачного фона: с ним подложка списка не рисуется и сквозь
        # неё просвечивает окно. Поэтому и радиус у списка маленький.
        self.popup.setAttribute(Qt.WA_ShowWithoutActivating)
        self.popup.setFocusPolicy(Qt.NoFocus)
        self.popup.setMouseTracking(True)
        self.popup.setItemDelegate(_OptionDelegate(self.popup))
        self.popup.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.popup.itemEntered.connect(lambda item: self._highlight(self.popup.row(item)))
        self.popup.itemClicked.connect(self._choose)

        self.textEdited.connect(self._edited)
        self.set_items(items)

    # --- данные -----------------------------------------------------------

    def set_items(self, items) -> None:
        self._items, self._aliases = [], {}
        for item in items:
            if isinstance(item, str):
                item = (item, item)
            self._items.append((item[0], item[1]))
            if len(item) > 2 and item[2]:
                self._aliases[item[0]] = tuple(item[2])
        self._show_value()

    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        self._set(value)
        self._show_value()

    def _title(self, value: str) -> str | None:
        for item_value, title in self._items:
            if item_value == value:
                return title
        return None

    def _show_value(self) -> None:
        if self._value:
            self.setText(self._title(self._value) or self._value)
        else:
            self.clear()
        self._set_error(False)

    def _set(self, value: str) -> None:
        if value != self._value:
            self._value = value
            self.valueChanged.emit(value)

    def _exact(self, text: str) -> tuple[str, str] | None:
        needle = text.strip().lower()
        for item in self._items:
            if needle and needle in (item[0].lower(), item[1].lower()):
                return item
        for item in self._items:
            if needle and needle in (a.lower() for a in self._aliases.get(item[0], ())):
                return item
        return None

    def matches(self, query: str) -> list[tuple[str, str]]:
        """Подходящие пункты: сначала точное, потом начало слова, потом подстрока."""
        needle = query.strip().lower()
        if not needle:
            return list(self._items)
        ranked = []
        for order, (value, title) in enumerate(self._items):
            v, t = value.lower(), title.lower()
            aliases = [a.lower() for a in self._aliases.get(value, ())]
            if needle in (v, t) or needle in aliases:
                rank = 0
            elif t.startswith(needle):
                rank = 1
            elif v.startswith(needle) or any(a.startswith(needle) for a in aliases):
                rank = 2
            elif needle in t or needle in v:
                rank = 3
            else:
                continue
            ranked.append((rank, order, value, title))
        return [(value, title) for _, _, value, title in sorted(ranked)]

    # --- ввод ---------------------------------------------------------------

    def _edited(self, text: str) -> None:
        self._typed = True
        self._set_error(False)
        if self.strict:
            exact = self._exact(text)
            self._set(exact[0] if exact else "")
        else:
            exact = self._exact(text)
            self._set(exact[0] if exact else text.strip())
        self._open(text)

    def _commit(self) -> bool:
        """Приводит набранное к значению. False — строгое поле без совпадения."""
        text = self.text().strip()
        if not text:
            self._set("")
            return True
        exact = self._exact(text)
        if exact is None and self.strict:
            found = self.matches(text)
            exact = found[0] if len(found) == 1 else None
        if exact is not None:
            self._set(exact[0])
            self.setText(exact[1])
            return True
        if self.strict:
            self._set("")
            self._set_error(True)
            return False
        self._set(text)
        return True

    def _choose(self, item: QListWidgetItem) -> None:
        self._set(item.data(Qt.UserRole))
        self.setText(item.text())
        self._typed = False
        self._navigated = False
        self._set_error(False)
        self._close()

    def _set_error(self, error: bool) -> None:
        if self.property("error") != ("1" if error else "0"):
            self.setProperty("error", "1" if error else "0")
            repolish(self)

    # --- список -------------------------------------------------------------

    def _open(self, query: str) -> None:
        found = self.matches(query)
        if not found or not self.hasFocus() or not self.isEnabled():
            self._close()
            return
        self.popup.clear()
        # Подсвечено только то, что Enter действительно выберет: первое
        # совпадение при наборе. Без набора ничего не подсвечено — Enter
        # оставляет поле как есть и переводит дальше.
        current = 0 if query else -1
        for value, title in found:
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, value)
            aside = value if value != title else ", ".join(self._aliases.get(value, ()))
            item.setData(Qt.UserRole + 1, aside)
            self.popup.addItem(item)
        self._highlight(current)

        rows = min(len(found), self.MAX_ROWS)
        height = rows * _OptionDelegate.HEIGHT + 12
        # Список шире поля, если иначе длинные названия обрезаются.
        metrics = self.popup.fontMetrics()
        needed = max(metrics.horizontalAdvance(title)
                     + (metrics.horizontalAdvance(aside) + 12 if aside else 0)
                     for title, aside in ((t, self.popup.item(i).data(Qt.UserRole + 1))
                                          for i, (_, t) in enumerate(found))) + 48
        width = max(self.width(), 240, min(needed, 480))
        pos = self.mapToGlobal(QPoint(0, self.height() + 4))
        area = self.screen().availableGeometry()
        if pos.y() + height > area.bottom():
            pos.setY(self.mapToGlobal(QPoint(0, 0)).y() - height - 4)
        pos.setX(max(area.left(), min(pos.x(), area.right() - width)))
        self.popup.setGeometry(pos.x(), pos.y(), width, height)
        if not self.popup.isVisible():
            self.popup.show()
            QApplication.instance().installEventFilter(self)
        self.popup.scrollToTop() if current < 0 else self.popup.scrollToItem(self.popup.item(current))

    def _close(self) -> None:
        if self.popup.isVisible():
            self.popup.hide()
            QApplication.instance().removeEventFilter(self)

    def _highlight(self, row: int) -> None:
        """Подсвечивает строку; -1 — ничего не подсвечено."""
        count = self.popup.count()
        if not count or row < 0:
            self.popup.model().setProperty("current_row", -1)
            self.popup.setCurrentRow(-1)
            self.popup.viewport().update()
            return
        row = min(row, count - 1)
        self.popup.model().setProperty("current_row", row)
        self.popup.setCurrentRow(row)
        self.popup.scrollToItem(self.popup.item(row))
        self.popup.viewport().update()

    def _current_row(self) -> int:
        row = self.popup.model().property("current_row")
        return row if isinstance(row, int) else -1

    def _move_highlight(self, delta: int) -> None:
        self._navigated = True
        row = self._current_row()
        self._highlight(0 if row < 0 else max(0, row + delta))

    def eventFilter(self, watched, event) -> bool:
        """Пока список открыт, слушаем всё приложение.

        Щелчок мимо поля и списка закрывает список, даже если щёлкнули
        по месту, которое не забирает фокус (фон карточки, подпись).
        Окно двинули, свернули или переключились на другое — тоже закрываем.
        """
        kind = event.type()
        if kind == QEvent.MouseButtonPress:
            point = event.globalPosition().toPoint()
            inside_popup = self.popup.geometry().contains(point)
            inside_field = self.rect().contains(self.mapFromGlobal(point))
            if not inside_popup and not inside_field:
                self._close()
        elif watched is self.window() and kind in (
                QEvent.Move, QEvent.Resize, QEvent.WindowDeactivate,
                QEvent.Hide, QEvent.WindowStateChange):
            self._close()
        return super().eventFilter(watched, event)

    def event(self, event) -> bool:
        # Escape должен закрыть список, а не сработать как горячая клавиша формы.
        if (event.type() == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape
                and self.popup.isVisible()):
            event.accept()
            return True
        return super().event(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._typed = False
        self._navigated = False
        QTimer.singleShot(0, self.selectAll)
        QTimer.singleShot(0, lambda: self._open(""))

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._close()
        self._commit()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.EnabledChange and not self.isEnabled():
            self._close()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        visible = self.popup.isVisible()
        if key in (Qt.Key_Up, Qt.Key_Down):
            if visible:
                self._move_highlight(1 if key == Qt.Key_Down else -1)
            else:
                self._open(self.text() if self._typed else "")
            return
        if key in (Qt.Key_PageUp, Qt.Key_PageDown) and visible:
            self._move_highlight(self.MAX_ROWS if key == Qt.Key_PageDown else -self.MAX_ROWS)
            return
        if key == Qt.Key_Escape and visible:
            self._close()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            # Выделенное берём, только если его выбирали: набором или стрелками.
            # Enter в пустом поле без выбора — «пропустить» (к оплате).
            item = self.popup.item(self._current_row()) if visible else None
            if item is not None and (self._typed or self._navigated):
                self._choose(item)
            else:
                self._close()
                if not self._commit():
                    self.selectAll()
                    return
            super().keyPressEvent(event)  # returnPressed — к следующему полю
            return
        super().keyPressEvent(event)


# --- календарь и срок ----------------------------------------------------

class CalendarView(QCalendarWidget):
    """Календарь: выбранный день — залитый круг, сегодня — обведён,
    нерабочие дни офиса приглушены.

    Стандартная отрисовка выделения при своём QSS почти не видна,
    поэтому ячейки рисуются здесь целиком.
    """

    def __init__(self, office: OfficeCalendar | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.office = office or OfficeCalendar()
        self.setLocale(QLocale(QLocale.Russian, QLocale.Russia))
        self.setFirstDayOfWeek(Qt.Monday)
        self.setGridVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setHorizontalHeaderFormat(QCalendarWidget.ShortDayNames)
        self.setMinimumSize(330, 280)

        header = QTextCharFormat()
        header.setForeground(QColor(theme.ON_SURFACE_VARIANT))
        header.setBackground(QColor(theme.CARD))
        header.setFontWeight(QFont.DemiBold)
        self.setHeaderTextFormat(header)
        # Иначе суббота и воскресенье в шапке красные.
        for day in (Qt.Saturday, Qt.Sunday):
            self.setWeekdayTextFormat(day, header)

        for name, kind in (("qt_calendar_prevmonth", "left"),
                           ("qt_calendar_nextmonth", "right")):
            button = self.findChild(QToolButton, name)
            if button is not None:
                button.setIcon(icon(kind))
                button.setIconSize(QSize(20, 20))

    def paintCell(self, painter: QPainter, rect: QRect, date: QDate) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(rect, QColor(theme.CARD))

        side = min(rect.width(), rect.height()) - 6
        circle = QRectF(0, 0, side, side)
        circle.moveCenter(QRectF(rect).center())
        font = QFont(painter.font())
        workday = self.office.is_workday(date.toPython())
        if date.month() != self.monthShown() or date < self.minimumDate():
            color = QColor(theme.OUTLINE_VARIANT)
        elif not workday:
            color = QColor(theme.OUTLINE)
        else:
            color = QColor(theme.ON_SURFACE)

        if date == self.selectedDate():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.PRIMARY if workday else theme.OUTLINE))
            painter.drawEllipse(circle)
            color = QColor(theme.ON_PRIMARY if workday else theme.CARD)
            font.setBold(True)
        elif date == QDate.currentDate():
            painter.setPen(QPen(QColor(theme.PRIMARY), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(circle.adjusted(1, 1, -1, -1))
            color = QColor(theme.PRIMARY)
            font.setBold(True)

        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignCenter, str(date.day()))
        painter.restore()


class CalendarPopup(QWidget):
    """Всплывающая карточка: день и время.

    Клавиатура: стрелки выбирают день, PageUp/PageDown листают месяц,
    Enter переводит к времени, второй Enter закрывает. Мышью: день, затем
    чип времени — он сразу закрывает окно.
    """

    picked = Signal(datetime)

    def __init__(self, value: datetime, times: list[str], office: OfficeCalendar,
                 parent: QWidget):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.office = office

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 8, 12, 16)  # место под тень
        card = QFrame()
        card.setObjectName("popupCard")
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 110 if theme.DARK else 60))
        card.setGraphicsEffect(shadow)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        title = QLabel("Срок готовности")
        title.setProperty("role", "title")
        self.summary = QLabel()
        self.summary.setProperty("role", "muted")
        layout.addWidget(title)
        layout.addWidget(self.summary)

        self.calendar = CalendarView(office)
        today = QDate.currentDate()
        self.calendar.setMinimumDate(min(today, QDate(value.date())))
        self.calendar.setSelectedDate(QDate(value.date()))
        layout.addWidget(self.calendar)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field_label("Время"))
        self.time = QLineEdit(f"{value:%H:%M}")
        self.time.setFixedWidth(80)
        self.time.setAlignment(Qt.AlignCenter)
        row.addWidget(self.time)
        for text in times:
            chip = Chip(text, checkable=False)
            chip.clicked.connect(lambda _=False, t=text: self._pick_time(t))
            row.addWidget(chip)
        row.addStretch(1)
        layout.addLayout(row)

        bottom = QHBoxLayout()
        hint = QLabel("Стрелки — день · Enter — время · Enter — готово")
        hint.setProperty("role", "caption")
        cancel = QPushButton("Отмена")
        cancel.setProperty("kind", "text")
        done = QPushButton("Готово")
        done.setProperty("kind", "primary")
        bottom.addWidget(hint, 1)
        bottom.addWidget(cancel)
        bottom.addWidget(done)
        layout.addLayout(bottom)

        self.calendar.selectionChanged.connect(self._update_summary)
        self.calendar.activated.connect(self._to_time)
        self.time.textEdited.connect(self._update_summary)
        self.time.returnPressed.connect(self._accept)
        cancel.clicked.connect(self.close)
        done.clicked.connect(self._accept)
        QShortcut(QKeySequence("Escape"), self, self.close)
        self._update_summary()

    def _current_time(self) -> time | None:
        return dates.parse_time(self.time.text())

    def _update_summary(self, *_) -> None:
        clock = self._current_time()
        ok = clock is not None
        self.time.setProperty("error", "0" if ok else "1")
        repolish(self.time)
        if not ok:
            self.summary.setText("Время в виде 14:30")
            set_role(self.summary, "error")
            return
        day = self.calendar.selectedDate().toPython()
        text = dates.describe(datetime.combine(day, clock), datetime.now())
        if self.office.is_workday(day):
            self.summary.setText(text)
            set_role(self.summary, "muted")
        else:
            self.summary.setText("Нерабочий день · " + text)
            set_role(self.summary, "warn")

    def _to_time(self, *_) -> None:
        self.time.setFocus()
        self.time.selectAll()

    def _pick_time(self, text: str) -> None:
        self.time.setText(text)
        self._accept()

    def _accept(self) -> None:
        clock = self._current_time()
        if clock is None:
            self._to_time()
            return
        self.picked.emit(datetime.combine(self.calendar.selectedDate().toPython(), clock))
        self.close()

    def show_under(self, anchor: QWidget) -> None:
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(-12, anchor.height()))
        area = anchor.screen().availableGeometry()
        if pos.y() + self.height() > area.bottom():
            pos.setY(anchor.mapToGlobal(QPoint(0, 0)).y() - self.height())
        pos.setX(max(area.left(), min(pos.x(), area.right() - self.width())))
        self.move(pos)
        self.show()
        self.calendar.setFocus()


class ReadyField(QWidget):
    """Срок готовности: поле, подпись словами и чипы пресетов.

    В поле можно писать как удобно («завтра 14», «+3»), подпись рядом
    сразу показывает, как это понято. Стрелки вверх и вниз перебирают
    пресеты, F4 открывает календарь, Enter переводит к следующему полю.
    Новая квитанция начинается с пустого поля: пустой срок означает
    «в день заполнения», так оформляют бланки и ксерокопии.

    Пресеты считаются в рабочих днях офиса. Пока лист «Офисы» не
    загрузился, рабочими считаются пн-пт; после загрузки срок, взятый из
    пресета, пересчитывается сам.
    """

    returnPressed = Signal()
    presetsChanged = Signal(list)

    CALENDAR_TIMES = ["10:00", "12:00", "14:00", "17:00"]

    def __init__(self, presets: list[DatePreset], parent: QWidget | None = None):
        super().__init__(parent)
        self.presets = list(presets)
        self.office = OfficeCalendar()
        self._value: datetime | None = None
        self._chips: list[Chip] = []

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("завтра 14")
        self.edit.setToolTip(
            "Пусто — срок в день заполнения (бланки, ксерокопии)"
            + "\nМожно писать словами: " + dates.EXAMPLE
            + "\n+3 — через три рабочих дня"
            + "\n↑ ↓ — пресеты, F4 — календарь, Enter — дальше")
        self.edit.setFixedWidth(180)
        self._calendar_action = self.edit.addAction(icon("calendar"), QLineEdit.TrailingPosition)
        self._calendar_action.setToolTip("Календарь  F4")
        self._calendar_action.triggered.connect(self.open_calendar)
        self.setFocusProxy(self.edit)

        self.summary = QLabel()
        self.summary.setProperty("role", "muted")
        self.summary.setFixedWidth(205)
        self.summary.setWordWrap(True)

        self.chips_box = QWidget()
        self.flow = FlowLayout(self.chips_box)

        row.addWidget(self.edit, 0, Qt.AlignTop)
        row.addWidget(self.summary, 0, Qt.AlignTop)
        row.addWidget(self.chips_box, 1)
        self.summary.setMinimumHeight(self.edit.sizeHint().height())

        self.edit.installEventFilter(self)
        self.edit.textEdited.connect(self._preview)
        self.edit.returnPressed.connect(self._enter)
        theme.notifier.changed.connect(
            lambda: self._calendar_action.setIcon(icon("calendar")))
        self._rebuild_chips()

    # --- значение -------------------------------------------------------

    def value(self) -> datetime | None:
        return self._value

    def set_value(self, value: datetime) -> None:
        self._value = value.replace(second=0, microsecond=0)
        self.edit.setText(dates.fmt(self._value))
        self._set_error(False)
        self._show_summary(self._value)
        self._sync_chips()

    def clear_value(self) -> None:
        """Пустой срок: в квитанцию уйдёт дата заполнения."""
        self._value = None
        self.edit.clear()
        self._set_error(False)
        self._show_empty()
        self._sync_chips()

    def reset(self) -> None:
        self.clear_value()

    def set_office_calendar(self, office: OfficeCalendar) -> None:
        """Рабочие дни пришли из таблицы. Срок из пресета пересчитываем."""
        match = self._matching()
        self.office = office
        self._rebuild_chips()
        if match >= 0:
            self.set_value(self.presets[match].resolve(datetime.now(), office))
        elif self._value is not None:
            self._show_summary(self._value)
        else:
            self._show_empty()

    def selectAll(self) -> None:
        self.edit.selectAll()

    def _parse(self, text: str) -> datetime | None:
        default = self._value.time() if self._value else time(17, 0)
        return dates.parse(text, datetime.now(), default, self.office)

    def _preview(self, text: str) -> None:
        if not text.strip():
            self._set_error(False)
            self._show_empty()
            return
        value = self._parse(text)
        if value is None:
            self.summary.setText("Например: " + dates.EXAMPLE)
            set_role(self.summary, "caption")
        else:
            self._set_error(False)
            self._show_summary(value)

    def _show_summary(self, value: datetime) -> None:
        text = dates.describe(value, datetime.now())
        if value < datetime.now():
            self.summary.setText("Уже прошло · " + text)
            set_role(self.summary, "warn")
        elif not self.office.is_workday(value.date()):
            self.summary.setText("Нерабочий день · " + text)
            set_role(self.summary, "warn")
        else:
            self.summary.setText(text)
            set_role(self.summary, "muted")

    def _show_empty(self) -> None:
        self.summary.setText("В день заполнения")
        set_role(self.summary, "muted")

    def _set_error(self, error: bool) -> None:
        self.edit.setProperty("error", "1" if error else "0")
        repolish(self.edit)

    def _commit(self) -> bool:
        if not self.edit.text().strip():
            self.clear_value()
            return True
        value = self._parse(self.edit.text())
        if value is None:
            self._set_error(True)
            self.summary.setText("Не понял дату. Например: " + dates.EXAMPLE)
            set_role(self.summary, "error")
            return False
        self.set_value(value)
        return True

    def _enter(self) -> None:
        if self._commit():
            self.returnPressed.emit()
        else:
            self.edit.selectAll()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.edit:
            if event.type() == QEvent.FocusIn:
                QTimer.singleShot(0, self.edit.selectAll)
            elif event.type() == QEvent.FocusOut:
                if not self._commit() and self._value is not None:
                    self.set_value(self._value)  # непонятное — возвращаем прежнее
            elif event.type() == QEvent.KeyPress:
                key = event.key()
                if key == Qt.Key_F4 or (key == Qt.Key_Down and event.modifiers() & Qt.AltModifier):
                    self.open_calendar()
                    return True
                if key in (Qt.Key_Up, Qt.Key_Down):
                    self._cycle(1 if key == Qt.Key_Down else -1)
                    return True
        return super().eventFilter(watched, event)

    def _cycle(self, step: int) -> None:
        if not self.presets:
            return
        current = self._matching()
        index = (current + step) % len(self.presets) if current >= 0 else 0
        self.set_value(self.presets[index].resolve(datetime.now(), self.office))
        self.edit.selectAll()

    # --- календарь ------------------------------------------------------

    def open_calendar(self) -> None:
        value = self._parse(self.edit.text()) or self._value or datetime.now()
        times = sorted({p.at for p in self.presets} | set(self.CALENDAR_TIMES))[:6]
        popup = CalendarPopup(value, times, self.office, self)
        popup.picked.connect(self._picked)
        popup.show_under(self.edit)

    def _picked(self, value: datetime) -> None:
        self.set_value(value)
        self.edit.setFocus()
        QTimer.singleShot(0, self.returnPressed.emit)

    # --- пресеты --------------------------------------------------------

    def _matching(self) -> int:
        if self._value is None:
            return -1
        now = datetime.now()
        for index, preset in enumerate(self.presets):
            if preset.resolve(now, self.office) == self._value:
                return index
        return -1

    def _rebuild_chips(self) -> None:
        self.flow.clear()
        self._chips = []
        now = datetime.now()
        for index, preset in enumerate(self.presets):
            chip = Chip(preset.label(now, self.office))
            chip.setToolTip(
                preset.rule
                + ("\nПервый: ↓ из пустого поля" if index == 0 else "")
                + "\nПравая кнопка — переставить или удалить")
            chip.clicked.connect(lambda _=False, p=preset: self._apply(p))
            chip.menuRequested.connect(lambda pos, i=index: self._chip_menu(i, pos))
            self.flow.addWidget(chip)
            self._chips.append(chip)
        self.add_chip = Chip("＋ Запомнить", checkable=False, add=True)
        self.add_chip.clicked.connect(self.remember)
        self.flow.addWidget(self.add_chip)
        self._sync_chips()

    def _apply(self, preset: DatePreset) -> None:
        self.set_value(preset.resolve(datetime.now(), self.office))
        self.edit.setFocus()

    def _new_preset(self) -> DatePreset | None:
        if self._value is None or self._matching() >= 0:
            return None
        return DatePreset.from_value(self._value, datetime.now(), self.office)

    def _sync_chips(self) -> None:
        match = self._matching()
        for index, chip in enumerate(self._chips):
            chip.setChecked(index == match)
        preset = self._new_preset()
        self.add_chip.setEnabled(preset is not None)
        if preset is not None:
            self.add_chip.setToolTip(f"Добавить пресет: {preset.rule.lower()}")
        elif match >= 0:
            self.add_chip.setToolTip("Такой пресет уже есть")
        else:
            self.add_chip.setToolTip("Запомнить можно срок на рабочий день офиса")

    def remember(self) -> None:
        preset = self._new_preset()
        if preset is None:
            return
        self.presets.append(preset)
        self._changed()

    def _chip_menu(self, index: int, pos: QPoint) -> None:
        menu = QMenu(self)
        if index > 0:
            menu.addAction("Поставить первым", lambda: self._move(index, 0))
            menu.addAction("Левее", lambda: self._move(index, index - 1))
        if index < len(self.presets) - 1:
            menu.addAction("Правее", lambda: self._move(index, index + 1))
        menu.addSeparator()
        menu.addAction("Удалить", lambda: self._remove(index))
        menu.exec(pos)

    def _move(self, index: int, target: int) -> None:
        self.presets.insert(target, self.presets.pop(index))
        self._changed()

    def _remove(self, index: int) -> None:
        del self.presets[index]
        self._changed()

    def _changed(self) -> None:
        self._rebuild_chips()
        self.presetsChanged.emit(list(self.presets))


class TemplateBar(QWidget):
    """Чипы шаблонов услуг под таблицей."""

    applyRequested = Signal(int)
    saveRequested = Signal()
    renameRequested = Signal(int)
    removeRequested = Signal(int)
    moveRequested = Signal(int, int)   # откуда, куда

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.flow = FlowLayout(self)
        self.set_names([])

    def set_names(self, names: list[str]) -> None:
        self.flow.clear()
        title = field_label("Шаблоны")
        self.flow.addWidget(title)
        for index, name in enumerate(names):
            chip = Chip(name, checkable=False)
            shortcut = f"Alt+{index + 1} · " if index < 9 else ""
            chip.setToolTip(shortcut + "правая кнопка — переименовать, переставить, удалить")
            chip.clicked.connect(lambda _=False, i=index: self.applyRequested.emit(i))
            chip.menuRequested.connect(
                lambda pos, i=index, count=len(names): self._menu(i, count, pos))
            self.flow.addWidget(chip)
        add = Chip("＋ Сохранить шаблон", checkable=False, add=True)
        add.setToolTip("Сохранить выделенные в таблице услуги (или все) как шаблон")
        add.clicked.connect(self.saveRequested)
        self.flow.addWidget(add)
        note = QLabel("Alt+1…9 — добавить шаблон" if names
                      else "Частые услуги можно сохранить и добавлять одним нажатием")
        note.setProperty("role", "caption")
        self.flow.addWidget(note)
        height = add.sizeHint().height()
        title.setMinimumHeight(height)
        note.setMinimumHeight(height)

    def _menu(self, index: int, count: int, pos: QPoint) -> None:
        menu = QMenu(self)
        menu.addAction("Переименовать…", lambda: self.renameRequested.emit(index))
        if index > 0:
            menu.addAction("Левее", lambda: self.moveRequested.emit(index, index - 1))
        if index < count - 1:
            menu.addAction("Правее", lambda: self.moveRequested.emit(index, index + 1))
        menu.addSeparator()
        menu.addAction("Удалить", lambda: self.removeRequested.emit(index))
        menu.exec(pos)
