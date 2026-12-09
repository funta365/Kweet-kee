"""Точка входа программы «Квит-ки» (Kweet-kee).

Все обращения к таблице идут через TaskRunner в рабочем потоке, окно
при этом продолжает отвечать. Форма очищается только после успешной
записи: при ошибке набранное остаётся на месте.
"""

from __future__ import annotations

from i18n import set_language, tr

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTimer, QTranslator
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDialog, QInputDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

import crm_sync
import theme
from config import Config, program_dir
import models
from models import Receipt
from local_repo import LocalRepo
from demo_data import receipts as demo_receipts
from profile_ui import SettingsDialog, choose_first_run
from offices import OfficeCalendars
from pdf import ReceiptRenderer, make_filename, resource_path
from presets import PresetStore
from pricelist import PriceList
from printing import print_pdf
from sheets import ReceiptWriteUnconfirmed, Repo
from tasks import TaskRunner
from ui_create import CreateTab
from ui_manage import DebtsTab, ReceiptsTab
from ui_widgets import Select, Tabs
from ui_window import FramelessWindow, TitleBar

log = logging.getLogger(__name__)

APP_NAME = "Квит-ки"


class MainWindow(FramelessWindow):
    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.office = config["office"]
        self.manager = config["manager"]
        # Строки журнала, не ушедшие в таблицу, ждут в файле рядом с программой.
        models.currency = tr(config["currency"] or "руб.")
        self.mode = config["mode"]
        user_data = Path(program_dir()) / self.mode
        user_data.mkdir(parents=True, exist_ok=True)
        if self.mode == "sheets":
            self.repo = Repo(config.credentials_path, config.books, config.current_year,
                             pending_path=str(user_data / "journal_pending.json"))
            crm_sync.initialize(config["crm_config"], user_data / "crm-outbox.sqlite3")
            years = sorted(config.books)
        else:
            samples = demo_receipts(self.office) if self.mode == "demo" else []
            self.repo = LocalRepo(user_data / "receipts.sqlite3", config["references"],
                                  config["start_number"], samples)
            years = self.repo.years(self.office)
        self.renderer = ReceiptRenderer(config.addresses, config["logo"],
                                        business_name=config["business_name"],
                                        business_type=tr(config["business_type"]),
                                        title=tr(config["receipt_title"]),
                                        copies=config["receipt_copies"],
                                        footer_paid=config["footer_paid"],
                                        footer_debt=config["footer_debt"],
                                        print_phone=config["print_phone"],
                                        print_comment=config["print_comment"],
                                        print_ready_at=config["print_ready_at"])
        self.runner = TaskRunner()
        self.prices: PriceList | None = None
        self.presets = PresetStore.load(str(user_data / 'presets.json'))

        self.setWindowTitle(f"{tr(APP_NAME)} — {self.office}, {self.manager}")
        self.create_tab = CreateTab(self.office, self.manager, None, self.presets,
                                    config["service_types"], config["language_service_types"],
                                    config["format_russian_phone"])
        self.debts_tab = DebtsTab()
        self.receipts_tab = ReceiptsTab(years)

        self.tabs = Tabs(self)
        self.tabs.addTab(self.create_tab, tr("Создать"))
        self.tabs.addTab(self.debts_tab, tr("Долги"))
        self.tabs.addTab(self.receipts_tab, tr("Квитанции"))
        self.tabs.currentChanged.connect(self._tab_changed)
        QShortcut(QKeySequence("Ctrl+Tab"), self, lambda: self.tabs.step(1))
        QShortcut(QKeySequence("Ctrl+Shift+Tab"), self, lambda: self.tabs.step(-1))

        self.title_bar = TitleBar(self, f"{self.office} · {self.manager}", self.tabs)
        self.title_bar.theme_switch.modeRequested.connect(self._set_theme)
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.title_bar)
        column.addWidget(self.tabs.stack, 1)
        self.setCentralWidget(central)
        self.crm_label = QLabel(self._storage_label())
        preferences = QPushButton(tr("Настройки"))
        preferences.clicked.connect(self._settings)
        self.statusBar().addPermanentWidget(preferences)
        self.statusBar().addPermanentWidget(self.crm_label)
        self.statusBar().showMessage(tr("Загружаю прайс…"))

        self.create_tab.save_requested.connect(self.save_receipt)
        self.create_tab.set_output_dir(self.config.output_dir)
        self.create_tab.choose_folder_requested.connect(self.choose_output_dir)
        self.debts_tab.refresh_requested.connect(self.load_debts)
        self.debts_tab.settle_requested.connect(self.settle_debt)
        self.debts_tab.reprint_requested.connect(self.reprint)
        self.receipts_tab.find_requested.connect(self.find_receipt)
        self.receipts_tab.void_requested.connect(self.void_receipt)
        self.receipts_tab.edit_requested.connect(self.edit_receipt)
        self.receipts_tab.reprint_requested.connect(self.reprint_receipt)
        self.create_tab.update_requested.connect(self.update_receipt)

        # Опрос очереди готовых задач из потока интерфейса.
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll)
        self.poll_timer.start(50)
        self.load_prices()
        self.load_offices()
        self.flush_journal()

    # --- фоновые операции ------------------------------------------------

    def _poll(self) -> None:
        self.crm_label.setText(self._storage_label())
        self.runner.poll()
        self.create_tab.set_busy(self.runner.busy)

    def _storage_label(self) -> str:
        if self.mode == "sheets":
            return tr("Google Таблицы · ") + crm_sync.status_text()
        return tr("Демонстрация · печать сохраняет PDF") if self.mode == "demo" else tr("Локальное хранилище")

    def _settings(self) -> None:
        if self.runner.busy:
            self.statusBar().showMessage(tr("Дождитесь завершения текущей операции"), 5000)
            return
        next_config = Config(self.config.path, self.config.data.copy())
        if SettingsDialog(next_config, self).exec() == QDialog.Accepted:
            QMessageBox.information(self, tr("Настройки"),
                                    tr("Настройки сохранены. Откройте программу заново для применения."))

    def _failed(self, error: Exception, what: str) -> None:
        log.error("%s: %s", what, error)
        self.statusBar().showMessage(f"{what}: {error}", 10000)
        QMessageBox.warning(self, what, str(error))

    def load_prices(self) -> None:
        def work():
            return PriceList.from_rows(self.repo.read_price_rows(),
                                       self.repo.read_language_rows())

        def done(prices: PriceList):
            self.prices = prices
            self.create_tab.set_prices(prices)
            self.renderer.short_name = prices.short
            self.statusBar().showMessage(
                tr("Прайс: {0} позиций, {1} языков").format(len(prices.items), len({code for group in prices.languages.values() for code in group})),
                5000)

        def failed(error: Exception):
            self.statusBar().showMessage(
                tr("Прайс не загружен, цены вводятся вручную: {0}").format(error), 15000)

        self.runner.submit(work, done, failed, name="prices", retries=2)

    def load_offices(self) -> None:
        """Рабочие дни офиса. Без них пресеты считают рабочими пн-пт."""
        def done(calendars: OfficeCalendars):
            self.create_tab.set_office_calendar(calendars.for_office(self.office))
            if calendars.problems:
                self.statusBar().showMessage(
                    tr("Лист «Офисы»: ") + "; ".join(calendars.problems), 15000)

        def failed(error: Exception):
            log.warning("Рабочие дни не загружены: %s", error)
            self.statusBar().showMessage(
                tr("Рабочие дни не загружены, считаю пн-пт: {0}").format(error), 15000)

        self.runner.submit(
            lambda: OfficeCalendars.from_rows(self.repo.read_office_rows()),
            done, failed, name="offices", retries=2)

    def save_receipt(self, receipt: Receipt, print_after: bool) -> None:
        if self.runner.busy:
            return
        self.statusBar().showMessage(tr("Записываю квитанцию…"))
        self.create_tab.set_busy(True)

        def work():
            self.repo.save_receipt(receipt)
            try:
                path = self._pdf_path(make_filename(receipt))
                self.renderer.render(receipt, path)
            except Exception as error:
                log.error("Ошибка PDF квитанции № %s", receipt.number, exc_info=error)
                return None
            return path

        def done(path: str | None):
            self.create_tab.clear()
            if path is None:
                message = (
                    tr("Квитанция № {0} записана. Создать PDF не удалось. Найдите квитанцию по номеру во вкладке «Квитанции», чтобы распечатать копию.").format(receipt.number)
                )
                self.statusBar().showMessage(message, 12000)
                QMessageBox.warning(self, tr("PDF не создан"), message)
                return
            self._status(tr("Квитанция № {0} сохранена: {1}").format(receipt.number, path))
            if print_after:
                self._print(path)

        def failed(error: Exception):
            log.error("Ошибка записи квитанции", exc_info=error)
            title = (tr("Запись квитанции не подтверждена")
                     if isinstance(error, ReceiptWriteUnconfirmed)
                     else tr("Квитанция не сохранена"))
            self.statusBar().showMessage(title, 10000)
            QMessageBox.warning(self, title, str(error))

        self.runner.submit(work, done, failed, name="save")

    def _status(self, message: str) -> None:
        """Сообщение об успехе; если журнал отложен — предупреждаем."""
        if self.repo.journal_delayed:
            message += (tr(" · Журнал изменений не записан из-за связи: строки сохранены на компьютере и уйдут при следующей записи"))
        self.statusBar().showMessage(message, 12000 if self.repo.journal_delayed else 8000)

    def flush_journal(self) -> None:
        """При запуске досылаем строки журнала, отложенные прошлым сбоем."""
        def done(left: int):
            if left:
                self.statusBar().showMessage(
                    tr("В журнал не ушло строк: {0}. Досылка при следующей записи").format(left), 10000)

        self.runner.submit(self.repo.flush_journal, done,
                           lambda e: log.warning("Журнал не дослан: %s", e), name="journal")

    def update_receipt(self, original: Receipt, year: int, receipt: Receipt,
                       print_after: bool) -> None:
        """Правка существующей квитанции. Без повторов: вставка строк не идемпотентна."""
        self.statusBar().showMessage(tr("Сохраняю изменения квитанции № {0}…").format(original.number))

        def work():
            updated, changes = self.repo.update_receipt(
                self.office, year, original.number, receipt, self.manager)
            path = None
            if changes:
                path = self._pdf_path(make_filename(updated, suffix=tr("изменена")))
                self.renderer.render(updated, path)
            return updated, changes, path

        def done(result):
            updated, changes, path = result
            self.create_tab.clear()
            if not changes:
                self.statusBar().showMessage(
                    tr("Квитанция № {0}: изменений нет, ничего не записано").format(updated.number), 8000)
                return
            self._status(tr("Квитанция № {0} изменена, в журнал записано изменений: {1}").format(updated.number, len(changes)))
            if print_after and path:
                self._print(path)
            self.receipts_tab.search(updated.number, year)

        self.runner.submit(work, done, lambda e: self._failed(e, tr("Изменения не сохранены")),
                           name="update")

    def edit_receipt(self, receipt: Receipt, year: int) -> None:
        self.create_tab.load_receipt(receipt, year)
        self.tabs.setCurrentWidget(self.create_tab)

    def reprint_receipt(self, receipt: Receipt) -> None:
        def work():
            path = self._pdf_path(make_filename(receipt, suffix=tr("копия")))
            self.renderer.render(receipt, path)
            return path

        self.runner.submit(work, self._print,
                           lambda e: self._failed(e, tr("Копия не напечатана")), name="reprint")

    def _print(self, path: str) -> None:
        """Печать уходит в рабочий поток: она может ждать принтер десятки секунд."""
        if self.mode == "demo":
            self._status(tr("Демо PDF: {0}").format(path))
            return
        self.statusBar().showMessage(tr("Отправляю на печать…"))

        def done(result):
            if not result.ok:
                self._failed(RuntimeError(result.message), tr("Печать не удалась"))
            elif result.needs_user_action:
                QMessageBox.information(self, tr("Печать"), result.message)
            else:
                self.statusBar().showMessage(result.message, 5000)

        self.runner.submit(
            lambda: print_pdf(path, self.config["printer"] or None),
            done, lambda e: self._failed(e, tr("Печать не удалась")), name="print")

    def load_debts(self) -> None:
        self.statusBar().showMessage(tr("Читаю долги…"))
        self.runner.submit(
            lambda: self.repo.debts(self.office),
            lambda debts: (self.debts_tab.set_debts(debts),
                           self.statusBar().showMessage(
                               tr("Долгов: {0}").format(len(debts)), 5000)),
            lambda e: self._failed(e, tr("Долги не загружены")),
            name="debts", retries=2)

    def settle_debt(self, debt, cash: int, card: int) -> None:
        self.statusBar().showMessage(tr("Провожу погашение…"))

        def work():
            receipt = self.repo.settle_debt(debt, cash, card, self.manager)
            path = self._pdf_path(make_filename(receipt, suffix=tr("погашение")))
            self.renderer.render(receipt, path)
            return path

        def done(path: str):
            self._status(tr("Долг погашен: {0}").format(path))
            self._print(path)
            self.load_debts()

        self.runner.submit(work, done,
                           lambda e: self._failed(e, tr("Погашение не проведено")),
                           name="settle")

    def reprint(self, debt) -> None:
        def work():
            receipt, _ = self.repo.find_receipt(debt.office, debt.number, debt.year)
            path = self._pdf_path(make_filename(receipt, suffix=tr("копия")))
            self.renderer.render(receipt, path)
            return path

        self.runner.submit(work, self._print,
                           lambda e: self._failed(e, tr("Копия не напечатана")),
                           name="reprint")

    def find_receipt(self, number: int, year: int) -> None:
        self.statusBar().showMessage(tr("Ищу квитанцию № {0}…").format(number))

        def work():
            receipt = self.repo.find_receipt(self.office, number, year)[0]
            return receipt, self.repo.history(self.office, year, number)

        def done(result):
            receipt, history = result
            self.receipts_tab.set_receipt(receipt, year)
            self.receipts_tab.set_history(history)
            self.statusBar().clearMessage()

        self.runner.submit(
            work, done,
            lambda e: (self.receipts_tab.set_receipt(None),
                       self._failed(e, tr("Квитанция не найдена"))),
            name="find")

    def void_receipt(self, number: int, year: int, reason: str, copy: bool) -> None:
        def done(receipt: Receipt):
            self._status(tr("Квитанция № {0} аннулирована").format(number))
            self.receipts_tab.search(number, year)
            if copy:
                self.create_tab.clear()
                self.create_tab.services.extend(receipt.services)
                self.create_tab._fill_table()
                self.create_tab.name.setText(receipt.name)
                self.create_tab.phone.setText(receipt.phone)
                self.create_tab._recalc()
                self.tabs.setCurrentWidget(self.create_tab)

        self.runner.submit(
            lambda: self.repo.void_receipt(self.office, number, year,
                                           reason, self.manager),
            done, lambda e: self._failed(e, tr("Аннулирование не прошло")),
            name="void")

    def choose_output_dir(self) -> None:
        """Папка для PDF. Запоминается в config.json."""
        path = QFileDialog.getExistingDirectory(
            self, tr("Папка для квитанций PDF"), self.config.output_dir)
        if not path:
            return
        self.config["output_dir"] = os.path.normpath(path)
        self.create_tab.set_output_dir(self.config.output_dir)
        self.statusBar().showMessage(tr("PDF сохраняются в {0}").format(self.config.output_dir), 6000)

    def _pdf_path(self, filename: str) -> str:
        """Путь к PDF. Папку создаём: её могли удалить или не завести."""
        os.makedirs(self.config.output_dir, exist_ok=True)
        return os.path.join(self.config.output_dir, filename)

    def _set_theme(self, mode: str) -> None:
        """Рычажок в заголовке. Выбор запоминается в config.json."""
        self.config["theme"] = mode
        theme.apply(QApplication.instance(), mode)

    def _tab_changed(self, index: int) -> None:
        if self.tabs.widget(index) is self.debts_tab and not self.debts_tab.debts:
            self.load_debts()

    def closeEvent(self, event) -> None:
        self.runner.shutdown()
        super().closeEvent(event)


def install_russian(app: QApplication) -> None:
    """Русские подписи стандартных кнопок Qt: «Отмена», «Да», «Нет».

    Файл qtbase_ru.qm лежит в переводах PySide6; в сборке PyInstaller он
    вложен в папку translations (см. Kweet-kee.spec), на всякий случай ищем
    и рядом с программой.
    """
    QLocale.setDefault(QLocale(QLocale.Russian, QLocale.Russia))
    translator = QTranslator(app)
    for folder in (QLibraryInfo.path(QLibraryInfo.TranslationsPath),
                   resource_path("translations"),
                   os.path.join(program_dir(), "translations")):
        if translator.load("qtbase_ru", folder):
            app.installTranslator(translator)
            return
    log.warning("Перевод Qt не найден, стандартные кнопки будут на английском")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(os.path.join(program_dir(), "kvitki.log"),
                                      encoding="utf-8"),
                  logging.StreamHandler()])

    app = QApplication(sys.argv)
    # Fusion честно слушает QSS и палитру. Родной стиль Windows 11 рисует
    # часть элементов по-своему, из-за чего тема выглядела бы пёстро.
    app.setStyle("Fusion")

    try:
        config = Config.load()
        language = config["ui_language"]
        if language not in ("en", "ru"):
            choice, accepted = QInputDialog.getItem(
                None, "Kweet-kee", "Interface language / Язык интерфейса",
                ["English", "Русский"], 1 if config["mode"] or QLocale.system().name().startswith("ru") else 0,
                False)
            if not accepted:
                return
            language = "ru" if choice == "Русский" else "en"
            config["ui_language"] = language
        set_language(language)
        if language == "ru":
            install_russian(app)
        else:
            QLocale.setDefault(QLocale("en_GB"))
        theme.apply(app, config["theme"], config["accent"])
        theme.follow_system(app)
        if not config["mode"] and not choose_first_run(config):
            return
        if config["mode"] == "sheets" and (config.current_year not in config.books or
                not os.path.isfile(config.credentials_path)):
            if SettingsDialog(config).exec() != QDialog.Accepted:
                return
    except (ValueError, OSError) as error:
        QMessageBox.critical(None, tr("Настройки"), str(error))
        return

    window = MainWindow(config)
    window.resize(1200, 800)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
