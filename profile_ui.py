"""First-run choice and reusable business settings."""
from __future__ import annotations

from i18n import tr

import json
import re
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget,
)

from demo_data import demo_profile


def choose_first_run(config, parent=None) -> bool:
    dialog = QMessageBox(parent)
    dialog.setWindowTitle(tr("Квит-ки"))
    dialog.setText(tr("Как хотите начать?"))
    dialog.setInformativeText(tr("Демо работает сразу с вымышленными квитанциями и без подключения."))
    demo = dialog.addButton(tr("Открыть демо"), QMessageBox.AcceptRole)
    office = dialog.addButton(tr("Настроить мой офис"), QMessageBox.ActionRole)
    dialog.addButton(QMessageBox.Cancel)
    dialog.setDefaultButton(demo)
    dialog.exec()
    if dialog.clickedButton() == demo:
        config.update(demo_profile(config["ui_language"]))
        return True
    return dialog.clickedButton() == office and SettingsDialog(config, parent).exec() == QDialog.Accepted


class SettingsDialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle(tr("Настройки Квит-ки"))
        self.resize(660, 580)
        self.fields = {}
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        business = self._tab(tabs, tr("Компания"))
        self.language = QComboBox()
        self.language.addItem("English", "en")
        self.language.addItem("Русский", "ru")
        self.language.setCurrentIndex(max(0, self.language.findData(config["ui_language"])))
        business.addRow(tr("Язык интерфейса"), self.language)
        for name, label in [
            ("business_name", tr("Название")), ("business_type", tr("Подзаголовок")),
            ("office", tr("Текущий офис")), ("manager", tr("Менеджер")),
        ]:
            self._line(business, name, label)
        self.offices = QPlainTextEdit("\n".join(config["offices"]))
        self.offices.setMaximumHeight(75)
        business.addRow(tr("Офисы, по одному в строке"), self.offices)
        self.addresses = self._json(business, tr("Адреса и контакты по офисам"), config.addresses)
        self._file(business, "logo", tr("Логотип"), tr("Изображения (*.png *.jpg *.jpeg)"))

        output = self._tab(tabs, tr("Квитанции"))
        for name, label in [
            ("receipt_title", tr("Заголовок")), ("currency", tr("Обозначение валюты")),
            ("footer_paid", tr("Подпись оплаченной квитанции")),
            ("footer_debt", tr("Подпись квитанции с долгом")),
            ("printer", tr("Имя принтера Windows")),
        ]:
            self._line(output, name, label)
        self._file(output, "output_dir", tr("Папка PDF"), "")
        self.copies = QSpinBox(minimum=1, maximum=2, value=config["receipt_copies"])
        output.addRow(tr("Копий на листе A4"), self.copies)
        self.start = QSpinBox(minimum=1, maximum=999999999, value=config["start_number"])
        output.addRow(tr("Начальный номер (локально)"), self.start)
        self.checks = {}
        for key, label in [("print_phone", tr("Печатать телефон")), ("print_comment", tr("Печатать комментарий")),
                           ("print_ready_at", tr("Печатать срок готовности")),
                           ("format_russian_phone", tr("Форматировать телефон по маске +7"))]:
            checkbox = QCheckBox(label)
            checkbox.setChecked(config[key])
            self.checks[key] = checkbox
            output.addRow(checkbox)

        reference = self._tab(tabs, tr("Справочники"))
        for name, label in [("service_types", tr("Виды услуг через запятую")),
                            ("language_service_types", tr("Услуги с выбором языка"))]:
            self._line(reference, name, label, ", ".join(config[name]))
        hint = QLabel(tr("Локальные справочники в формате JSON. В режиме Google используются листы книги."))
        hint.setWordWrap(True)
        reference.addRow(hint)
        self.refs = self._json(reference, tr("Прайс, языки, календарь"), config["references"])

        integration = self._tab(tabs, tr("Хранилище и интеграции"))
        self.mode = QComboBox()
        self.mode.addItem(tr("На этом компьютере"), "local")
        self.mode.addItem(tr("Google Таблицы"), "sheets")
        if config["mode"] == "demo":
            self.mode.addItem(tr("Демо"), "demo")
        self.mode.setCurrentIndex(max(0, self.mode.findData(config["mode"])))
        integration.addRow(tr("Хранилище"), self.mode)
        self.books = self._json(integration, tr("Книги {год: ID}"), config["books"])
        self._file(integration, "credentials", tr("Ключ Google (JSON)"), "JSON (*.json)")
        self._file(integration, "crm_config", tr("Настройки CRM (JSON)"), "JSON (*.json)")
        hint = QLabel(tr("Подключения загружаются только в режиме Google. Локальные и демонстрационные данные хранятся отдельно."))
        hint.setWordWrap(True)
        integration.addRow(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _tab(self, tabs, title):
        page = QWidget()
        form = QFormLayout(page)
        tabs.addTab(page, title)
        return form

    def _line(self, form, name, title, value=None):
        field = QLineEdit(self.config[name] if value is None else value)
        self.fields[name] = field
        form.addRow(title, field)
        return field

    def _file(self, form, name, title, filters):
        row = QHBoxLayout()
        field = QLineEdit(self.config[name])
        self.fields[name] = field
        button = QPushButton(tr("Обзор"))

        def browse():
            path = (QFileDialog.getOpenFileName(self, title, "", filters)[0] if filters
                    else QFileDialog.getExistingDirectory(self, title))
            if path:
                field.setText(path)

        button.clicked.connect(browse)
        row.addWidget(field)
        row.addWidget(button)
        form.addRow(title, row)

    def _json(self, form, title, value):
        field = QPlainTextEdit(json.dumps(value, ensure_ascii=False, indent=2))
        form.addRow(title, field)
        return field

    def _dict(self, field, title):
        value = json.loads(field.toPlainText())
        if not isinstance(value, dict):
            raise ValueError(tr("{0}: нужен объект JSON").format(title))
        return value

    def _save(self):
        try:
            values = {name: field.text().strip() for name, field in self.fields.items()}
            offices = list(dict.fromkeys(s.strip() for s in self.offices.toPlainText().splitlines() if s.strip()))
            if not values["business_name"] or not values["manager"] or not offices:
                raise ValueError(tr("Укажите название, менеджера и хотя бы один офис"))
            values["office"] = values["office"] or offices[0]
            if values["office"] not in offices:
                raise ValueError(tr("Текущий офис должен быть в списке офисов"))
            addresses = self._dict(self.addresses, tr("Адреса"))
            if any(not isinstance(lines, list) or any(not isinstance(s, str) for s in lines)
                   for lines in addresses.values()):
                raise ValueError(tr("У каждого офиса должен быть массив строк адреса"))
            refs = self._dict(self.refs, tr("Справочники"))
            required = {"prices": {"Офис", "Тип услуги", "Документ", "Цена"},
                        "languages": {"Язык", "Группа"}, "calendars": {"Рабочие дни"}}
            for key, columns in required.items():
                rows = refs.get(key, [])
                if not isinstance(rows, list) or any(not isinstance(row, dict) or
                    not columns <= row.keys() or any(not isinstance(v, str) for v in row.values())
                    for row in rows):
                    raise ValueError(tr("{0}: нужны строки с полями {1}").format(key, ', '.join(sorted(columns))))
            books = self._dict(self.books, tr("Книги"))
            for year, book in books.items():
                if not re.fullmatch(r"\d{4}", year) or not isinstance(book, str) or not re.fullmatch(r"[\w-]+", book):
                    raise ValueError(tr("Для книг укажите год и ID каждой таблицы"))
            mode = self.mode.currentData()
            if mode == "sheets":
                if str(self.config.current_year) not in books:
                    raise ValueError(tr("Добавьте ID книги для текущего года"))
                if not values["credentials"] or not Path(values["credentials"]).is_file():
                    raise ValueError(tr("Укажите существующий файл ключа Google"))
                if values["crm_config"] and not Path(values["crm_config"]).is_file():
                    raise ValueError(tr("Файл настроек CRM не найден"))
            if values["logo"] and not Path(values["logo"]).is_file():
                raise ValueError(tr("Файл логотипа не найден"))
            for key in ("service_types", "language_service_types"):
                values[key] = list(dict.fromkeys(s.strip() for s in values[key].split(",") if s.strip()))
            values.update(ui_language=self.language.currentData(), offices=offices, office_addresses=addresses, references=refs, books=books,
                          mode=mode, receipt_copies=self.copies.value(), start_number=self.start.value())
            values.update({key: check.isChecked() for key, check in self.checks.items()})
            self.config.update(values)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, tr("Настройки"), str(error))
            return
        self.accept()
