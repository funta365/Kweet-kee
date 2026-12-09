"""Вкладка «Создать квитанцию».

Главная задача — скорость. Поэтому:
  * услуга добавляется строкой прямо под таблицей, без модального окна;
  * Enter переводит на следующее поле, а на последнем добавляет услугу
    и возвращает курсор к названию документа для следующей позиции;
  * документ подсказывается из прайса, цена подставляется сама;
  * цена «от» подсвечивается и требует подтверждения;
  * срок готовности ставится пресетом, пишется словами («завтра 14»)
    или выбирается в календаре; стрелки вверх и вниз перебирают пресеты;
  * частые услуги сохраняются шаблонами, Alt+1…9 добавляет шаблон;
  * Enter в пустом «Документе» переводит к оплате: наличные уже равны
    сумме (Enter — всё наличными), меньшая сумма оставляет остаток на
    карту, следующий Enter встаёт на «Сохранить и печать», ещё один её
    нажимает — руки не уходят с клавиатуры;
  * карточка, в которой курсор, подсвечена — видно, на каком шаге;
  * F2 и F3 закрывают оплату целиком наличными или картой;
  * Ctrl+Enter сохраняет и печатает.
"""

from __future__ import annotations

import os
from dataclasses import replace

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIntValidator, QKeySequence, QShortcut
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from models import PRICE_FROM_LIST, PRICE_MANUAL, Receipt, Service, format_money
from offices import OfficeCalendar
from presets import PresetStore, ServiceTemplate
from pricelist import PriceList
import theme
from ui_widgets import (ReadyField, SearchSelect, Select, TemplateBar,
                        HintLabel, field_label, icon, repolish, set_role)

SERVICE_KINDS = ["Перевод", "Бланк", "Ксерокопия", "Апостиль", "Нотариус",
                 "Доплата", "Прочее"]
# Код уходит в квитанцию, название видно в поле. Искать можно по обоим.
LANGS = [
    ("RU", "Русский"), ("UZ", "Узбекский"), ("TG", "Таджикский"),
    ("UK", "Украинский"), ("KK", "Казахский"), ("KY", "Киргизский"),
    ("BE", "Белорусский"), ("MO", "Молдавский"), ("RO", "Румынский"),
    ("AZ", "Азербайджанский"), ("HY", "Армянский"), ("KA", "Грузинский"),
    ("EN", "Английский"), ("DE", "Немецкий"), ("TR", "Турецкий"),
    ("TK", "Туркменский"), ("FR", "Французский"), ("ES", "Испанский"),
    ("IT", "Итальянский"), ("NL", "Нидерландский"), ("LV", "Латышский"),
    ("LT", "Литовский"), ("ET", "Эстонский"), ("PL", "Польский"),
    ("CS", "Чешский"), ("SK", "Словацкий"), ("HU", "Венгерский"),
    ("EL", "Греческий"), ("DA", "Датский"), ("NO", "Норвежский"),
    ("PT", "Португальский"), ("SR", "Сербский"), ("HR", "Хорватский"),
    ("ME", "Черногорский"), ("FI", "Финский"), ("SV", "Шведский"),
    ("CA", "Каталонский"),
]
DISCOUNTS = ["Без скидки", "5%", "10%", "15%", "20%"]


def money(value: int) -> str:
    return format_money(value)


def template_name(services: list[Service]) -> str:
    """Название шаблона по умолчанию: «Паспорт UZ→RU +1»."""
    first = services[0]
    name = first.doc or first.kind
    if first.lang_from or first.lang_to:
        name += f" {first.lang_from}→{first.lang_to}"
    if len(services) > 1:
        name += f" +{len(services) - 1}"
    return name


class ServicesTable(QTableWidget):
    """Таблица услуг, которая просит только свою минимальную высоту.

    Форма лежит в прокрутке, а панель шаблонов переносит кнопки по
    строкам — из-за этого высота формы считается по желаемым размерам
    блоков. Стандартная таблица желает лишнего, и на обычном окне
    появлялась прокрутка. Свободное место таблица всё равно получает
    растяжением.
    """

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width(), self.minimumHeight())


class CreateTab(QWidget):
    """Форма новой квитанции."""

    save_requested = Signal(Receipt, bool)  # квитанция, печатать ли
    update_requested = Signal(object, int, object, bool)  # исходная, год, новая, печатать ли
    choose_folder_requested = Signal()      # выбрать папку для PDF

    def __init__(self, office: str, manager: str, prices: PriceList | None,
                 store: PresetStore, service_types=(), language_service_types=(),
                 format_russian_phone=True):
        super().__init__()
        self.office = office
        self.manager = manager
        self.prices = prices
        self.store = store
        self.service_types = list(service_types) or SERVICE_KINDS
        self.language_service_types = set(language_service_types)
        self.format_russian_phone = format_russian_phone
        self.services: list[Service] = []
        self.templates: list[ServiceTemplate] = store.templates(office)
        self._price_is_hint = False
        self._editing: int | None = None
        # Услуги шаблона, цену которых менеджер должен проверить сам.
        self._pending: list[Service] = []
        self._pending_name = ""
        # Правка существующей квитанции: (исходная квитанция, год книги).
        self._edit: tuple[Receipt, int] | None = None

        # Форма в прокрутке: на низком экране (ноутбук 768 px) появится
        # полоса прокрутки, а таблица услуг не схлопнется до одной строки.
        page = QWidget()
        page.setObjectName("formPage")
        scroll = QScrollArea()
        scroll.setObjectName("formScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(8)
        layout.addWidget(self._build_edit_banner())
        self.client_box = self._build_client()
        self.services_box = self._build_services()
        self.payment_box = self._build_payment()
        layout.addWidget(self.client_box)
        layout.addWidget(self.services_box, 1)
        layout.addWidget(self.payment_box)
        layout.addLayout(self._build_actions())

        self._wire_keyboard()
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self.ready.reset()
        self._recalc()

    # --- блоки формы --------------------------------------------------

    def _build_edit_banner(self) -> QFrame:
        """Плашка режима правки: видно, что меняется старая квитанция."""
        self.edit_banner = QFrame()
        self.edit_banner.setObjectName("editBanner")
        self.edit_banner.setAttribute(Qt.WA_StyledBackground)
        row = QHBoxLayout(self.edit_banner)
        row.setContentsMargins(14, 2, 6, 2)
        self.edit_label = QLabel()
        self.edit_label.setProperty("role", "banner")
        self.edit_label.setWordWrap(True)
        cancel = QPushButton("Отменить правку")
        cancel.setProperty("kind", "text")
        cancel.clicked.connect(self.clear)
        row.addWidget(self.edit_label, 1)
        row.addWidget(cancel)
        self.edit_banner.hide()
        return self.edit_banner

    def load_receipt(self, receipt: Receipt, year: int) -> None:
        """Открывает существующую квитанцию для правки.

        Номер и дата создания остаются прежними, изменения при сохранении
        уходят в журнал.
        """
        self.clear()
        self._edit = (receipt, year)

        def clean(text: str) -> str:
            return "" if (text or "").strip() == "Не указано" else (text or "")

        self.name.setText(clean(receipt.name))
        self.phone.setText(clean(receipt.phone))
        self.comment.setText(receipt.comment or "")
        self.services = [replace(s) for s in receipt.services]
        self._fill_table()
        same_day = (receipt.ready_at and receipt.ready_at.replace(second=0, microsecond=0)
                    == receipt.created_at.replace(second=0, microsecond=0))
        if receipt.ready_at and not same_day:
            self.ready.set_value(receipt.ready_at)
        self.cash.setText(str(receipt.cash))
        self.card.setText(str(receipt.card))
        label = f"{receipt.discount_percent}%" if receipt.discount_percent else DISCOUNTS[0]
        if self.discount.findText(label) < 0:
            self.discount.addItem(label)
        self.discount.setCurrentText(label)

        who = f" · {clean(receipt.name)}" if clean(receipt.name) else ""
        self.edit_label.setText(
            f"Правка квитанции № {receipt.number} от {receipt.created_at:%d.%m.%Y %H:%M}{who}. "
            "Изменения попадут в журнал")
        self.edit_banner.show()
        self.print_button.setText("Сохранить изменения и печать  Ctrl+Enter")
        self.pdf_button.setText("Сохранить изменения  Ctrl+S")
        self._recalc()
        self.name.setFocus()

    def _exit_edit(self) -> None:
        self._edit = None
        self.edit_banner.hide()
        self.print_button.setText("Сохранить и печать  Ctrl+Enter")
        self.pdf_button.setText("Сохранить PDF  Ctrl+S")

    def _build_client(self) -> QGroupBox:
        box = QGroupBox("Клиент")
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        self.name = QLineEdit(placeholderText="Фамилия и имя")
        self.phone = QLineEdit(placeholderText="+7 (___) ___-__-__")
        self.comment = QLineEdit(placeholderText="Необязательно")
        for column, (label, widget) in enumerate(
                (("ФИО", self.name), ("Телефон", self.phone),
                 ("Комментарий", self.comment))):
            grid.addWidget(field_label(label), 0, column * 2)
            grid.addWidget(widget, 0, column * 2 + 1)

        self.ready = ReadyField(self.store.dates(self.office))
        self.ready.presetsChanged.connect(
            lambda presets: self.store.set_dates(self.office, presets))
        grid.addWidget(field_label("Готово"), 1, 0, Qt.AlignTop | Qt.AlignLeft)
        grid.addWidget(self.ready, 1, 1, 1, 5)
        grid.itemAtPosition(1, 0).widget().setMinimumHeight(
            self.name.sizeHint().height())

        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 2)
        grid.setColumnStretch(5, 3)
        if self.format_russian_phone:
            self.phone.textEdited.connect(self._format_phone)
        else:
            self.phone.setPlaceholderText("Номер телефона")
        return box

    def _build_services(self) -> QGroupBox:
        box = QGroupBox()
        box.setProperty("compact", "1")
        outer = QVBoxLayout(box)
        outer.setSpacing(10)

        # Шапка: заголовок и подсказка справа. У подсказки постоянное место,
        # поэтому «Позиции нет в прайсе…» не раздвигает форму.
        header = QHBoxLayout()
        title = QLabel("Услуги")
        title.setObjectName("cardTitle")
        title.setProperty("role", "cardtitle")
        self.hint = HintLabel()
        self.hint.setProperty("role", "warn")
        header.addWidget(title)
        header.addSpacing(16)
        header.addWidget(self.hint, 1)
        outer.addLayout(header)

        self.table = ServicesTable(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Услуга", "Документ", "Язык с", "Язык на", "Цена", "Кол-во", "Сумма"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for col in (0, 2, 3, 4, 5, 6):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.doubleClicked.connect(lambda index: self.edit_row(index.row()))
        # Не меньше трёх услуг на виду, даже с плашкой правки и подсказками.
        self.table.setMinimumHeight(38 + 3 * 32 + 2)
        outer.addWidget(self.table, 1)

        self.templates_bar = TemplateBar()
        self.templates_bar.applyRequested.connect(self.apply_template)
        self.templates_bar.saveRequested.connect(self.save_template)
        self.templates_bar.renameRequested.connect(self.rename_template)
        self.templates_bar.removeRequested.connect(self.remove_template)
        self.templates_bar.moveRequested.connect(self.move_template)
        self._refresh_templates()
        outer.addWidget(self.templates_bar)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.kind = Select(self.service_types)
        self.kind.view().setMinimumWidth(260)
        self.doc = SearchSelect(placeholder="Документ")
        self.lang_from = SearchSelect(LANGS, strict=True, placeholder="Язык")
        self.lang_to = SearchSelect(LANGS, strict=True, placeholder="Язык")
        self.price = QLineEdit(placeholderText="Цена")
        self.price.setValidator(QIntValidator(0, 1_000_000, self))
        self.qty = QLineEdit("1")
        self.qty.setValidator(QIntValidator(1, 9999, self))
        self.add_button = QPushButton("Добавить")
        self.add_button.setProperty("kind", "primary")
        self.remove_button = QPushButton("Убрать")
        self.remove_button.setProperty("kind", "danger")

        for widget, width, label in (
            (self.kind, 150, None), (self.doc, 0, None),
            (self.lang_from, 140, "с"), (self.lang_to, 140, "на"),
            (self.price, 96, None), (self.qty, 70, None),
        ):
            if label:
                row.addWidget(field_label(label))
            if width:
                widget.setFixedWidth(width)
            row.addWidget(widget, 0 if width else 1)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        outer.addLayout(row)


        self.kind.currentTextChanged.connect(self._kind_changed)
        for widget in (self.doc, self.lang_from, self.lang_to):
            widget.valueChanged.connect(self._suggest_price)
        self.price.textEdited.connect(self._price_edited)
        self.add_button.clicked.connect(self.add_service)
        self.remove_button.clicked.connect(self.remove_selected)
        self._kind_changed(self.kind.currentText())
        return box

    def _build_payment(self) -> QGroupBox:
        """Оплата в две строки: шапка с итогом и одна строка полей.

        Итог стоит в шапке карточки справа от заголовка, поэтому отдельная
        строка под него не нужна — освободившаяся высота идёт таблице услуг.
        """
        box = QGroupBox()
        box.setProperty("compact", "1")
        grid = QGridLayout(box)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
        self.cash = QLineEdit("0")
        self.cash.setValidator(QIntValidator(0, 10_000_000, self))
        self.card = QLineEdit("0")
        self.card.setValidator(QIntValidator(0, 10_000_000, self))
        self.discount = Select(DISCOUNTS)
        self.all_cash = QPushButton("Всё наличными  F2")
        self.all_card = QPushButton("Всё картой  F3")
        for button in (self.all_cash, self.all_card):
            button.setProperty("kind", "tonal")

        self.total_label = QLabel()
        self.total_label.setProperty("role", "total")
        self.paid_label = QLabel()
        self.paid_label.setProperty("role", "money")
        self.debt_label = QLabel()
        self.debt_label.setProperty("role", "debt")

        header = QHBoxLayout()
        title = QLabel("Оплата")
        title.setObjectName("cardTitle")
        title.setProperty("role", "cardtitle")
        header.addWidget(title)
        # Подсказка шагов оплаты — между заголовком и итогом, место постоянное.
        self.pay_hint = HintLabel(Qt.AlignLeft)
        self.pay_hint.setProperty("role", "muted")
        header.addSpacing(16)
        header.addWidget(self.pay_hint, 1)
        header.addSpacing(16)
        header.addWidget(self.total_label)
        header.addSpacing(18)
        header.addWidget(self.paid_label)
        header.addSpacing(18)
        header.addWidget(self.debt_label)
        grid.addLayout(header, 0, 0, 1, 8)

        self.discount.setFixedWidth(130)
        for column, widget in enumerate((
                field_label("Наличными"), self.cash, field_label("Картой"), self.card,
                field_label("Скидка"), self.discount, self.all_cash, self.all_card)):
            grid.addWidget(widget, 1, column)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)

        self.cash.textEdited.connect(self._recalc)
        self.card.textEdited.connect(self._recalc)
        self.discount.currentIndexChanged.connect(self._recalc)
        self.all_cash.clicked.connect(lambda: self._pay_all(self.cash, self.card))
        self.all_card.clicked.connect(lambda: self._pay_all(self.card, self.cash))
        return box

    def _build_actions(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.clear_button = QPushButton("Очистить")
        self.clear_button.setProperty("kind", "text")
        self.folder_button = QPushButton()
        self.folder_button.setProperty("kind", "text")
        self.folder_button.setFocusPolicy(Qt.NoFocus)
        self.folder_button.clicked.connect(self._folder_menu)
        theme.notifier.changed.connect(
            lambda: self.folder_button.setIcon(icon("folder", theme.PRIMARY, 18)))
        self.folder_button.setIcon(icon("folder", theme.PRIMARY, 18))
        self._output_dir = ""
        self.pdf_button = QPushButton("Сохранить PDF  Ctrl+S")
        self.print_button = QPushButton("Сохранить и печать  Ctrl+Enter")
        self.print_button.setProperty("kind", "primary")
        row.addWidget(self.clear_button)
        row.addWidget(self.folder_button)
        row.addStretch(1)
        row.addWidget(self.pdf_button)
        row.addWidget(self.print_button)
        self.clear_button.clicked.connect(self.clear)
        self.pdf_button.clicked.connect(lambda: self._save(print_after=False))
        self.print_button.clicked.connect(lambda: self._save(print_after=True))
        return row

    # --- клавиатура ---------------------------------------------------

    def _wire_keyboard(self) -> None:
        self._chain = [self.name, self.phone, self.comment, self.ready, self.doc,
                       self.lang_from, self.lang_to, self.price, self.qty]
        for widget in self._chain[:-1]:
            if widget is not self.doc:
                widget.returnPressed.connect(lambda w=widget: self._focus_after(w))
        self.doc.returnPressed.connect(self._doc_enter)
        self.qty.returnPressed.connect(self.add_service)
        self.cash.returnPressed.connect(self._cash_enter)
        self.card.returnPressed.connect(self._card_enter)
        # У QPushButton Enter по умолчанию не нажимает кнопку, только пробел.
        for button in (self.print_button, self.pdf_button):
            button.installEventFilter(self)
        QShortcut(QKeySequence("F2"), self,
                  lambda: self._pay_all(self.cash, self.card))
        QShortcut(QKeySequence("F3"), self,
                  lambda: self._pay_all(self.card, self.cash))
        QShortcut(QKeySequence("Ctrl+Return"), self,
                  lambda: self._save(print_after=True))
        QShortcut(QKeySequence("Ctrl+S"), self,
                  lambda: self._save(print_after=False))
        QShortcut(QKeySequence("Delete"), self.table, self.remove_selected)
        QShortcut(QKeySequence("Escape"), self, self.cancel_editing)
        for number in range(1, 10):
            QShortcut(QKeySequence(f"Alt+{number}"), self,
                      lambda n=number: self.apply_template(n - 1))

    # --- прайс ---------------------------------------------------------

    def set_prices(self, prices: PriceList | None) -> None:
        self.prices = prices
        self._refresh_languages()
        self._refresh_kinds()
        self._kind_changed(self.kind.currentText())

    def _refresh_languages(self) -> None:
        """Языки из листа «Языки» дополняют и переименовывают встроенные.

        Русский первым, остальные по алфавиту названия.
        """
        names = dict(LANGS)
        if self.prices:
            names.update(self.prices.names)
        russian = [("RU", names.pop("RU", "Русский"))]
        items = russian + sorted(names.items(), key=lambda pair: pair[1])
        for widget in (self.lang_from, self.lang_to):
            widget.set_items(items)

    def _refresh_kinds(self) -> None:
        """Типы услуг берутся из прайса офиса.

        Так в ОБ появляется «Перевод (заверение в Москве)», и выбор
        варианта заверения виден в квитанции и в отчёте.
        """
        items = list(self.service_types)
        if self.prices:
            for kind in self.prices.kinds(self.office):
                if kind not in items:
                    items.append(kind)
        current = self.kind.currentText()
        self.kind.blockSignals(True)
        self.kind.clear()
        self.kind.addItems(items)
        self.kind.setCurrentText(current if current in items else items[0])
        self.kind.blockSignals(False)

    def _kind_changed(self, kind: str) -> None:
        needs_lang = (kind in self.language_service_types if self.language_service_types
                      else kind.startswith("Перевод") or kind == "Нотариус")
        self.lang_from.setEnabled(needs_lang)
        self.lang_to.setEnabled(needs_lang)
        if not needs_lang:
            self.lang_from.set_value("")
            self.lang_to.set_value("")
        if self.prices:
            docs = [doc for _, doc in self.prices.documents(self.office, kind) if doc]
            if not docs:
                docs = [doc for _, doc in self.prices.documents(self.office) if doc]
            self.doc.set_items([(doc, doc, self.prices.aliases(doc)) for doc in sorted(set(docs))])
        self._suggest_price()

    def set_office_calendar(self, office: OfficeCalendar) -> None:
        self.ready.set_office_calendar(office)

    def _lookup(self, service: Service) -> tuple[int | None, bool]:
        if not self.prices:
            return None, False
        return self.prices.lookup(self.office, service.kind, service.doc,
                                  service.lang_from, service.lang_to)

    def _suggest_price(self, *_) -> None:
        """Подставляет цену из прайса, если позиция в нём есть."""
        if not self.prices:
            return
        price, hint = self.prices.lookup(
            self.office, self.kind.currentText(), self.doc.value(),
            self.lang_from.value(), self.lang_to.value())
        self._price_is_hint = bool(hint)
        if price is None:
            self.price.setProperty("hint", "0")
            self.hint.setText("Позиции нет в прайсе, укажите цену вручную"
                              if self.doc.value() else "")
        else:
            self.price.setText(str(price))
            self.price.setProperty("hint", "1" if hint else "0")
            self.hint.setText("Цена ориентировочная, подтвердите сумму"
                              if hint else "")
        repolish(self.price)

    def _price_edited(self, *_) -> None:
        """Правка руками снимает подсветку и метку «из прайса»."""
        self._price_is_hint = False
        self.price.setProperty("hint", "0")
        repolish(self.price)
        self.hint.setText("")

    # --- услуги ---------------------------------------------------------

    def add_service(self) -> None:
        price = int(self.price.text() or 0)
        qty = int(self.qty.text() or 0)
        kind = self.kind.currentText()
        doc = self.doc.value()
        if not price or not qty:
            self.hint.setText("Заполните цену и количество")
            self.price.setFocus()
            return
        if self._price_is_hint:
            self.hint.setText("Цена ориентировочная, подтвердите сумму и нажмите ещё раз")
            self._price_edited()
            self.price.setFocus()
            self.price.selectAll()
            return

        from_list = bool(self.prices and self.prices.lookup(
            self.office, kind, doc,
            self.lang_from.value(), self.lang_to.value())[0] == price)
        service = Service(
            kind=kind, doc=doc,
            lang_from=self.lang_from.value(),
            lang_to=self.lang_to.value(),
            price=price, qty=qty,
            price_source=PRICE_FROM_LIST if from_list else PRICE_MANUAL,
        )
        if self._editing is None:
            self.services.append(service)
        else:
            self.services[self._editing] = service
            self._stop_editing()
        self._fill_table()
        self._clear_row()
        self._recalc()
        if self._pending:
            self._load_pending()
        else:
            self._pending_name = ""
            self.doc.setFocus()

    def _fill_row(self, service: Service) -> None:
        if self.kind.findText(service.kind) < 0:
            self.kind.addItem(service.kind)
        self.kind.setCurrentText(service.kind)
        self.doc.set_value(service.doc)
        self.lang_from.set_value(service.lang_from)
        self.lang_to.set_value(service.lang_to)
        self.qty.setText(str(service.qty))

    def _clear_row(self) -> None:
        self.doc.set_value("")
        self.qty.setText("1")
        self.price.clear()
        self.hint.setText("")

    def _context_menu(self, point) -> None:
        row = self.table.rowAt(point.y())
        if row < 0:
            return
        if row not in {i.row() for i in self.table.selectedIndexes()}:
            self.table.selectRow(row)
        menu = QMenu(self)
        menu.addAction("Изменить", lambda: self.edit_row(row))
        menu.addAction("Сохранить как шаблон…", self.save_template)
        menu.addSeparator()
        menu.addAction("Удалить", self.remove_selected)
        menu.exec(self.table.viewport().mapToGlobal(point))

    def edit_row(self, row: int) -> None:
        """Возвращает услугу в строку ввода, сохраняя её место в списке."""
        if not 0 <= row < len(self.services):
            return
        service = self.services[row]
        self._pending.clear()
        self._editing = row
        self._fill_row(service)
        self.price.setText(str(service.price))
        self._price_is_hint = False
        self.add_button.setText("Сохранить")
        self.hint.setText(f"Правка услуги {row + 1}. Escape — отмена")
        self.doc.setFocus()

    def _stop_editing(self) -> None:
        self._editing = None
        self.add_button.setText("Добавить")
        self.hint.setText("")

    def cancel_editing(self) -> None:
        if self._editing is None and not self._pending_name:
            return
        self._stop_editing()
        self._pending.clear()
        self._pending_name = ""
        self._clear_row()

    def remove_selected(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            del self.services[row]
        if rows:
            self._stop_editing()
            self._fill_table()
            self._recalc()

    def _fill_table(self) -> None:
        self.table.setRowCount(len(self.services))
        for row, s in enumerate(self.services):
            cells = [s.kind, s.doc, s.lang_from, s.lang_to,
                     str(s.price), str(s.qty), str(s.total)]
            for col, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if col >= 4:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table.setItem(row, col, item)

    # --- шаблоны ----------------------------------------------------------

    def apply_template(self, index: int) -> None:
        """Добавляет услуги шаблона.

        Цена берётся из текущего прайса. Если её там нет или она «от»,
        услуга встаёт в строку ввода, и менеджер подтверждает цену Enter.
        """
        if not 0 <= index < len(self.templates):
            return
        template = self.templates[index]
        self.cancel_editing()
        added = 0
        for service in template.services:
            price, hint = self._lookup(service)
            if price is not None and not hint:
                self.services.append(replace(service, price=price,
                                             price_source=PRICE_FROM_LIST))
                added += 1
            elif price is None and service.price and self.prices is None:
                # Прайс не загрузился: работаем по цене из шаблона.
                self.services.append(replace(service, price_source=PRICE_MANUAL))
                added += 1
            else:
                self._pending.append(service)
        if added:
            self._fill_table()
            self._recalc()
        if self._pending:
            self._pending_name = template.name
            self._load_pending()
        else:
            self.hint.setText(f"Добавлен шаблон «{template.name}»")

    def _load_pending(self) -> None:
        service = self._pending.pop(0)
        self._fill_row(service)
        price, _ = self._lookup(service)
        if price is None and service.price:
            self.price.setText(str(service.price))
        left = f", дальше ещё {len(self._pending)}" if self._pending else ""
        self.hint.setText(
            f"Шаблон «{self._pending_name}»: проверьте цену «{service.doc or service.kind}»"
            f" и нажмите Enter{left}")
        self.price.setFocus()
        self.price.selectAll()

    def _refresh_templates(self) -> None:
        self.templates_bar.set_names([t.name for t in self.templates])

    def _store_templates(self) -> None:
        self.store.set_templates(self.office, self.templates)
        self._refresh_templates()

    def save_template(self) -> None:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        services = [self.services[r] for r in rows] if rows else list(self.services)
        if not services:
            self.hint.setText("Добавьте услуги в таблицу, затем сохраните их шаблоном")
            return
        name, ok = QInputDialog.getText(
            self, "Новый шаблон", "Как подписать шаблон на кнопке:",
            text=template_name(services))
        name = name.strip()
        if not ok or not name:
            return
        self.templates.append(ServiceTemplate(name, [replace(s) for s in services]))
        self._store_templates()
        number = len(self.templates)
        self.hint.setText(f"Шаблон «{name}» сохранён"
                          + (f", Alt+{number} добавляет его" if number <= 9 else ""))

    def rename_template(self, index: int) -> None:
        template = self.templates[index]
        name, ok = QInputDialog.getText(
            self, "Переименовать шаблон", "Новое название:", text=template.name)
        if ok and name.strip():
            template.name = name.strip()
            self._store_templates()

    def remove_template(self, index: int) -> None:
        del self.templates[index]
        self._store_templates()

    def move_template(self, index: int, target: int) -> None:
        self.templates.insert(target, self.templates.pop(index))
        self._store_templates()

    # --- папка PDF --------------------------------------------------------

    def set_output_dir(self, path: str) -> None:
        """Показывает, куда уйдёт PDF: последние две папки пути."""
        self._output_dir = path
        parts = os.path.normpath(path).split(os.sep)
        short = os.sep.join(parts[-2:]) if len(parts) > 2 else path
        self.folder_button.setText(f"PDF: {short}")
        self.folder_button.setToolTip(f"Квитанции PDF сохраняются в\n{path}")

    def _folder_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Выбрать папку…", self.choose_folder_requested.emit)
        open_action = menu.addAction("Открыть папку", self._open_folder)
        open_action.setEnabled(os.path.isdir(self._output_dir))
        menu.exec(self.folder_button.mapToGlobal(self.folder_button.rect().bottomLeft()))

    def _open_folder(self) -> None:
        if os.path.isdir(self._output_dir):
            os.startfile(self._output_dir)

    # --- переходы по Enter ------------------------------------------------

    def _focus_after(self, widget: QWidget) -> None:
        """Следующее доступное поле цепочки: языки у бланка выключены."""
        index = self._chain.index(widget)
        for target in self._chain[index + 1:]:
            if target.isEnabled():
                target.setFocus()
                target.selectAll()
                return

    def _doc_enter(self) -> None:
        if (not self.doc.value() and self.services and self._editing is None
                and not self._pending):
            self.go_to_payment()
            return
        self._focus_after(self.doc)

    def go_to_payment(self) -> None:
        receipt = self.build_receipt()
        if not receipt.paid:
            self.cash.setText(str(receipt.total))
            self._recalc()
        self.hint.setText("")
        self.cash.setFocus()
        self.cash.selectAll()
        self._pay_hint("Enter — всё наличными. Впишите меньше — остаток предложу картой. "
                       "Скидка — Shift+Tab… или мышью")

    def _cash_enter(self) -> None:
        receipt = self.build_receipt()
        if receipt.cash >= receipt.total:
            self.card.setText("0")
            self._recalc()
            self._to_save()
            return
        self.card.setText(str(receipt.total - receipt.cash))
        self._recalc()
        self.card.setFocus()
        self.card.selectAll()
        self._pay_hint(f"Enter — остаток {money(receipt.total - receipt.cash)} картой. "
                       "Впишите меньше, чтобы оставить долг")

    def _card_enter(self) -> None:
        self._recalc()
        self._to_save()

    def _to_save(self) -> None:
        receipt = self.build_receipt()
        problems = receipt.validate()
        if problems:
            self._pay_hint("; ".join(problems), "error")
            self.cash.setFocus()
            self.cash.selectAll()
            return
        debt = f"Останется долг {money(receipt.debt)} · " if receipt.debt else ""
        self._pay_hint(debt + "Enter — сохранить и напечатать · Ctrl+S — только PDF "
                       "· Shift+Tab — назад")
        self.print_button.setFocus()

    def _pay_hint(self, text: str, role: str = "muted") -> None:
        self.pay_hint.setText(text)
        set_role(self.pay_hint, role)

    def eventFilter(self, watched, event) -> bool:
        if (event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and watched in (self.print_button, self.pdf_button)):
            if watched.isEnabled():
                watched.click()
            return True
        return super().eventFilter(watched, event)

    def _focus_changed(self, _old, new) -> None:
        """Подсвечивает карточку, в которой сейчас курсор."""
        on_actions = new in (self.print_button, self.pdf_button)
        for box in (self.client_box, self.services_box, self.payment_box):
            active = new is not None and (box.isAncestorOf(new)
                                          or (box is self.payment_box and on_actions))
            value = "1" if active else "0"
            if box.property("active") != value:
                box.setProperty("active", value)
                repolish(box)
                for title in box.findChildren(QLabel, "cardTitle"):
                    repolish(title)
        if new is not None and self.services_box.isAncestorOf(new):
            self._pay_hint("")

    # --- деньги ---------------------------------------------------------

    def _pay_all(self, target: QLineEdit, other: QLineEdit) -> None:
        receipt = self.build_receipt()
        other.setText("0")
        target.setText(str(receipt.total))
        self._recalc()

    def _recalc(self, *_) -> None:
        receipt = self.build_receipt()
        self.total_label.setText(f"Итого: {money(receipt.total)}")
        self.paid_label.setText(f"Оплачено: {money(receipt.paid)}")
        self.debt_label.setText(f"Долг: {money(receipt.debt)}")
        self.debt_label.setVisible(bool(receipt.debt))
        ready = bool(self.services)
        self.print_button.setEnabled(ready)
        self.pdf_button.setEnabled(ready)
        self.doc.setPlaceholderText("Документ · пусто + Enter — к оплате"
                                    if ready else "Документ")

    def _format_phone(self, text: str) -> None:
        """Приводит телефон к +7 (900) 000-00-00 по мере ввода."""
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits.startswith("8"):
            digits = "7" + digits[1:]
        elif digits and not digits.startswith("7"):
            # Менеджер набирает сразу с девятки, семёрку добавляем сами.
            digits = "7" + digits
        digits = digits[:11]
        if not digits:
            self.phone.setText("")
            return
        out = "+" + digits[0]
        if len(digits) > 1:
            out += " (" + digits[1:4]
        if len(digits) >= 5:
            out += ") " + digits[4:7]
        if len(digits) >= 8:
            out += "-" + digits[7:9]
        if len(digits) >= 10:
            out += "-" + digits[9:11]
        self.phone.setText(out)

    # --- сбор и очистка ---------------------------------------------------

    def build_receipt(self) -> Receipt:
        percent = 0
        text = self.discount.currentText()
        if text.endswith("%"):
            percent = int(text.rstrip("%"))
        receipt = Receipt(
            office=self.office, manager=self.manager,
            name=self.name.text().strip(),
            phone=self.phone.text().strip(),
            comment=self.comment.text().strip(),
            services=list(self.services),
            ready_at=self.ready.value(),
            cash=int(self.cash.text() or 0),
            card=int(self.card.text() or 0),
            discount_percent=percent,
        )
        if self._edit is not None:
            # Старая квитанция без изменений в услугах и скидке сохраняет
            # свою скидку в рублях, даже если считалась до округления.
            original = self._edit[0]
            if (original.discount_percent == receipt.discount_percent
                    and original.subtotal == receipt.subtotal):
                receipt.discount_rub = original.discount_rub
        # Пустой срок — в день заполнения: бланки и ксерокопии отдают сразу.
        created = self._edit[0].created_at if self._edit is not None else receipt.created_at
        if receipt.ready_at is None:
            receipt.ready_at = created.replace(second=0, microsecond=0)
        return receipt

    def _save(self, print_after: bool) -> None:
        receipt = self.build_receipt()
        problems = receipt.validate()
        if problems:
            self.hint.setText("; ".join(problems))
            return
        if self._edit is not None:
            original, year = self._edit
            self.update_requested.emit(original, year, receipt, print_after)
            return
        self.save_requested.emit(receipt, print_after)

    def set_busy(self, busy: bool) -> None:
        """Пока идёт запись, кнопки заблокированы от второго нажатия."""
        self.print_button.setEnabled(not busy and bool(self.services))
        self.pdf_button.setEnabled(not busy and bool(self.services))

    def clear(self) -> None:
        self._exit_edit()
        self.services.clear()
        self._fill_table()
        self._stop_editing()
        self._pending.clear()
        self._pending_name = ""
        for field in (self.name, self.phone, self.comment, self.price):
            field.clear()
        self.doc.set_value("")
        self.lang_from.set_value("")
        self.lang_to.set_value("")
        self.qty.setText("1")
        self.ready.reset()
        self.cash.setText("0")
        self.card.setText("0")
        self.discount.setCurrentIndex(0)
        self.hint.setText("")
        self._pay_hint("")
        self._recalc()
        self.name.setFocus()
