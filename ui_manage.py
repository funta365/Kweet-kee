"""Вкладки «Долги» и «Аннулирование».

Долги собираются из текущей книги и из архивных, поэтому в списке
встречаются квитанции прошлых лет — у них в первой колонке стоит год.
Погашение прошлогоднего долга закрывает исходную квитанцию в архиве и
кладёт строку погашения в текущую книгу, чтобы касса дня сходилась.
"""

from __future__ import annotations

from i18n import tr

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIntValidator

import theme
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QGridLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from models import Debt, Receipt, format_money

DEBT_COLUMNS = ["Квитанция", "Дата", "ФИО", "Телефон", "Менеджер", "Долг"]
SERVICE_COLUMNS = ["Услуга", "Документ", "Язык с", "Язык на", "Цена", "Кол-во", "Сумма"]


def money(value: int) -> str:
    return format_money(value)


def fill_services(table: QTableWidget, receipt: Receipt | None) -> None:
    services = receipt.services if receipt else []
    table.setRowCount(len(services))
    for row, s in enumerate(services):
        cells = [tr(s.kind), s.doc, s.lang_from, s.lang_to,
                 str(s.price), str(s.qty), str(s.total)]
        for col, text in enumerate(cells):
            item = QTableWidgetItem(text)
            if col >= 4:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(row, col, item)


class SettleDialog(QDialog):
    """Сколько внесли наличными и картой."""

    def __init__(self, debt: Debt, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Погашение квитанции {0}").format(debt.label))
        self.debt = debt

        grid = QGridLayout(self)
        grid.addWidget(QLabel(tr("{0}, долг {1}").format(debt.name, money(debt.amount))), 0, 0, 1, 4)
        self.cash = QLineEdit("0")
        self.card = QLineEdit("0")
        for field in (self.cash, self.card):
            field.setValidator(QIntValidator(0, 10_000_000, self))
            field.textEdited.connect(self._update)
        grid.addWidget(QLabel(tr("Наличными")), 1, 0)
        grid.addWidget(self.cash, 1, 1)
        grid.addWidget(QLabel(tr("Картой")), 1, 2)
        grid.addWidget(self.card, 1, 3)

        all_cash = QPushButton(tr("Весь долг наличными"))
        all_card = QPushButton(tr("Весь долг картой"))
        all_cash.clicked.connect(lambda: self._all(self.cash, self.card))
        all_card.clicked.connect(lambda: self._all(self.card, self.cash))
        grid.addWidget(all_cash, 2, 0, 1, 2)
        grid.addWidget(all_card, 2, 2, 1, 2)

        self.remainder = QLabel()
        self.remainder.setProperty("role", "muted")
        grid.addWidget(self.remainder, 3, 0, 1, 4)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self)
        self.buttons.button(QDialogButtonBox.Ok).setText(tr("Погасить"))
        self.buttons.button(QDialogButtonBox.Ok).setProperty("kind", "primary")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        grid.addWidget(self.buttons, 4, 0, 1, 4)
        self._update()

    def _all(self, target: QLineEdit, other: QLineEdit) -> None:
        other.setText("0")
        target.setText(str(self.debt.amount))
        self._update()

    def _update(self, *_) -> None:
        left = self.debt.amount - self.amount
        self.remainder.setText(
            tr("Долг закрывается полностью") if left == 0
            else tr("Останется долга: {0}").format(money(left)) if left > 0
            else tr("Больше долга на {0}").format(money(-left)))
        ok = self.buttons.button(QDialogButtonBox.Ok)
        ok.setEnabled(0 < self.amount <= self.debt.amount)

    @property
    def amount(self) -> int:
        return int(self.cash.text() or 0) + int(self.card.text() or 0)


class DebtsTab(QWidget):
    """Список непогашенных квитанций."""

    refresh_requested = Signal()
    settle_requested = Signal(object, int, int)   # долг, наличные, карта
    reprint_requested = Signal(object)            # долг

    def __init__(self):
        super().__init__()
        self.debts: list[Debt] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)

        top = QHBoxLayout()
        self.search = QLineEdit(placeholderText=tr("Поиск по фамилии, телефону или номеру"))
        self.refresh = QPushButton(tr("Обновить"))
        top.addWidget(self.search, 1)
        top.addWidget(self.refresh)
        layout.addLayout(top)

        self.table = QTableWidget(0, len(DEBT_COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(label) for label in DEBT_COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        for col in (0, 1, 3, 4, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setProperty("role", "muted")
        self.reprint = QPushButton(tr("Печать копии"))
        self.settle = QPushButton(tr("Погасить"))
        self.settle.setProperty("kind", "primary")
        bottom.addWidget(self.summary)
        bottom.addStretch(1)
        bottom.addWidget(self.reprint)
        bottom.addWidget(self.settle)
        layout.addLayout(bottom)

        self.search.textChanged.connect(self._fill)
        self.refresh.clicked.connect(self.refresh_requested)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(self._settle_clicked)
        self.settle.clicked.connect(self._settle_clicked)
        self.reprint.clicked.connect(
            lambda: self.selected() and self.reprint_requested.emit(self.selected()))
        self._selection_changed()

    def set_debts(self, debts: list[Debt]) -> None:
        self.debts = debts
        self._fill()

    def selected(self) -> Debt | None:
        rows = {i.row() for i in self.table.selectedIndexes()}
        if not rows:
            return None
        return self.table.item(rows.pop(), 0).data(Qt.UserRole)

    def _visible(self) -> list[Debt]:
        query = self.search.text().strip().lower()
        if not query:
            return self.debts
        return [d for d in self.debts
                if query in d.name.lower() or query in d.phone.lower()
                or query in str(d.number) or query in d.label.lower()]

    def _fill(self) -> None:
        debts = self._visible()
        self.table.setRowCount(len(debts))
        for row, debt in enumerate(debts):
            label = debt.label if debt.year else str(debt.number)
            cells = [label, debt.created_at, debt.name, debt.phone,
                     debt.manager, str(debt.amount)]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col == 5:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if col == 0:
                    item.setData(Qt.UserRole, debt)
                self.table.setItem(row, col, item)
        total = sum(d.amount for d in debts)
        self.summary.setText(tr("Квитанций: {0}, долга на {1}").format(len(debts), money(total)))
        self._selection_changed()

    def _selection_changed(self) -> None:
        has = self.selected() is not None
        self.settle.setEnabled(has)
        self.reprint.setEnabled(has)

    def _settle_clicked(self) -> None:
        debt = self.selected()
        if debt is None:
            return
        dialog = SettleDialog(debt, self)
        if dialog.exec() == QDialog.Accepted:
            self.settle_requested.emit(
                debt, int(dialog.cash.text() or 0), int(dialog.card.text() or 0))


HISTORY_COLUMNS = ["Время", "Действие", "Поле", "Было", "Стало", "Кто", "Комментарий"]
# Колонки строки журнала, которые показываются в истории (см. history.JOURNAL_HEADERS).
HISTORY_FROM_JOURNAL = [0, 4, 5, 6, 7, 8, 9]


class ReceiptsTab(QWidget):
    """Поиск квитанции: состав, история изменений, правка, копия, аннулирование."""

    find_requested = Signal(int, int)                  # номер, год
    void_requested = Signal(int, int, str, bool)       # номер, год, причина, копия
    edit_requested = Signal(object, int)               # квитанция, год
    reprint_requested = Signal(object)                 # квитанция

    def __init__(self, years: list[int]):
        super().__init__()
        self.receipt: Receipt | None = None
        self.book_year = max(years) if years else 0   # год книги найденной квитанции

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        search_box = QGroupBox(tr("Найти квитанцию"))
        row = QHBoxLayout(search_box)
        self.number = QLineEdit(placeholderText=tr("Номер"))
        self.number.setValidator(QIntValidator(1, 999999, self))
        self.number.setFixedWidth(120)
        self.year = QLineEdit(str(max(years) if years else ""))
        self.year.setValidator(QIntValidator(2000, 2100, self))
        self.year.setFixedWidth(90)
        self.find = QPushButton(tr("Найти"))
        self.find.setProperty("kind", "primary")
        row.addWidget(QLabel("№"))
        row.addWidget(self.number)
        row.addWidget(QLabel(tr("Год")))
        row.addWidget(self.year)
        row.addWidget(self.find)
        row.addStretch(1)
        layout.addWidget(search_box)

        self.info = QLabel(tr("Введите номер квитанции"))
        self.info.setProperty("role", "muted")
        self.info.setWordWrap(True)
        layout.addWidget(self.info)

        self.table = QTableWidget(0, len(SERVICE_COLUMNS))
        self.table.setHorizontalHeaderLabels([tr(label) for label in SERVICE_COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.table, 2)

        actions = QHBoxLayout()
        self.edit = QPushButton(tr("Изменить квитанцию"))
        self.edit.setProperty("kind", "primary")
        self.edit.setToolTip(tr("Откроет квитанцию в форме. Все изменения попадут в журнал"))
        self.copy_print = QPushButton(tr("Печать копии"))
        actions.addWidget(self.edit)
        actions.addWidget(self.copy_print)
        actions.addStretch(1)
        layout.addLayout(actions)

        history_box = QGroupBox(tr("История изменений"))
        history_layout = QVBoxLayout(history_box)
        self.history = QTableWidget(0, len(HISTORY_COLUMNS))
        self.history.setHorizontalHeaderLabels([tr(label) for label in HISTORY_COLUMNS])
        self.history.verticalHeader().setVisible(False)
        self.history.setEditTriggers(QAbstractItemView.NoEditTriggers)
        # Одна строка на запись: перенос раздувал строки до одной на экран.
        # Длинный текст обрезается многоточием, целиком — во всплывающей подсказке.
        self.history.setWordWrap(False)
        self.history.setTextElideMode(Qt.ElideRight)
        self.history.verticalHeader().setDefaultSectionSize(32)
        header = self.history.horizontalHeader()
        for col in range(len(HISTORY_COLUMNS)):
            header.setSectionResizeMode(
                col, QHeaderView.Stretch if col in (3, 4, 6) else QHeaderView.ResizeToContents)
        history_layout.addWidget(self.history)
        layout.addWidget(history_box, 3)

        bottom = QHBoxLayout()
        self.reason = QLineEdit(placeholderText=tr("Причина аннулирования"))
        self.copy = QCheckBox(tr("Перенести услуги в новую квитанцию"))
        self.void = QPushButton(tr("Аннулировать"))
        self.void.setProperty("kind", "danger")
        bottom.addWidget(self.reason, 1)
        bottom.addWidget(self.copy)
        bottom.addWidget(self.void)
        layout.addLayout(bottom)

        self.find.clicked.connect(self._find_clicked)
        self.number.returnPressed.connect(self._find_clicked)
        self.void.clicked.connect(self._void_clicked)
        self.edit.clicked.connect(
            lambda: self.receipt and self.edit_requested.emit(self.receipt, self.book_year))
        self.copy_print.clicked.connect(
            lambda: self.receipt and self.reprint_requested.emit(self.receipt))
        self.set_receipt(None)

    def _find_clicked(self) -> None:
        if self.number.text() and self.year.text():
            self.find_requested.emit(int(self.number.text()), int(self.year.text()))

    def search(self, number: int, year: int) -> None:
        """Показать квитанцию по номеру: после правки или аннулирования."""
        self.number.setText(str(number))
        self.year.setText(str(year))
        self.find_requested.emit(number, year)

    def set_history(self, rows: list[list[str]]) -> None:
        """Строки журнала по квитанции: новые сверху, действие цветом."""
        colors = {"изменена": theme.WARN,
                  "погашение": theme.PRIMARY, "аннулирована": theme.ERROR}
        rows = list(reversed(rows))
        self.history.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row = row + [""] * (10 - len(row))
            for c, source in enumerate(HISTORY_FROM_JOURNAL):
                value = row[source]
                if c in (1, 2):
                    value = tr(value)
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if c == 1:
                    item.setForeground(QColor(colors.get(row[source], theme.ON_SURFACE)))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                self.history.setItem(r, c, item)

    def set_receipt(self, receipt: Receipt | None, year: int | None = None) -> None:
        self.receipt = receipt
        if year is not None:
            self.book_year = year
        fill_services(self.table, receipt)
        active = receipt is not None and receipt.status != "аннулирована"
        self.void.setEnabled(active)
        self.reason.setEnabled(active)
        self.copy.setEnabled(active)
        self.edit.setEnabled(active)
        self.copy_print.setEnabled(receipt is not None)
        if receipt is None:
            self.info.setText(tr("Введите номер квитанции"))
            self.set_history([])
            return
        status = "" if active else tr(". Уже аннулирована")
        self.info.setText(
            tr("№ {0} от {1:%d.%m.%Y %H:%M}, {2}. Итого {3}, оплачено {4}, долг {5}{6}").format(receipt.number, receipt.created_at, receipt.name or tr("без имени"), money(receipt.total), money(receipt.paid), money(receipt.debt), status))

    def _void_clicked(self) -> None:
        if self.receipt is None:
            return
        reason = self.reason.text().strip()
        if not reason:
            self.info.setText(tr("Укажите причину аннулирования"))
            self.reason.setFocus()
            return
        confirm = QMessageBox.question(
            self, tr("Аннулирование"),
            tr("Аннулировать квитанцию № {0} на {1}?\nДействие не отменяется.").format(self.receipt.number, money(self.receipt.total)),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return
        self.void_requested.emit(self.receipt.number, self.book_year,
                                 reason, self.copy.isChecked())
