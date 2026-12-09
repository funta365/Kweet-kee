"""Работа с книгами Google Sheets.

Один класс Repo на всю программу. Умеет:
  * открывать текущую и архивные книги по идентификатору;
  * строго проверять шапку листа и падать с внятной ошибкой вместо
    подстановки индексов наугад;
  * выдавать следующий номер квитанции без отката к единице;
  * дописывать строки через append_rows с автоматическим добавлением
    строк в лист, поэтому место в таблице не кончается;
  * собирать долги из текущей и архивных книг;
  * читать прайс и справочник языков.

Все методы блокирующие и рассчитаны на вызов из фонового потока.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import date, datetime

import crm_sync

import gspread
from google.oauth2.service_account import Credentials
from requests.exceptions import ConnectionError as RequestConnectionError, Timeout

from history import (CHANGED, JOURNAL_HEADERS, JOURNAL_SHEET, SETTLED, VOIDED,
                     Change, journal_rows, money, receipt_changes)
from models import (
    PRICE_FROM_LIST,
    ROW_PAYMENT,
    ROW_SEPARATOR,
    ROW_SERVICE,
    STATUS_ACTIVE,
    STATUS_PAYMENT,
    STATUS_VOIDED,
    Debt,
    Receipt,
    Service,
)

log = logging.getLogger(__name__)

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

DATE_FORMAT = "%d.%m.%Y %H:%M"
DATE_ONLY = "%d.%m.%Y"

# Шапка листа офиса. Порядок обязателен, программа сверяет его при открытии.
HEADERS = [
    "№",                      # A
    "Дата заполнения",        # B
    "ФИО Заказчика",          # C
    "Телефон",                # D
    "Услуга",                 # E
    "Документ",               # F
    "Язык с",                 # G
    "Язык на",                # H
    "Цена",                   # I
    "Кол-во",                 # J
    "Сумма",                  # K
    "Итого оплачено",         # L
    "Наличными",              # M
    "Картой",                 # N
    "Долг",                   # O
    "Дата выполнения",        # P
    "Менеджер",               # Q
    "Комментарий",            # R
    "Дата полной оплаты",     # S
    "Статус",                 # T
    "Скидка %",               # U
    "Скидка руб.",            # V
    "Сумма без скидки",       # W
    "Дата аннулирования",     # X
    "Офис",                   # Y
    "Тип строки",             # Z
    "Исходная квитанция",     # AA
    "Источник цены",          # AB
]

PRICE_SHEET = "Прайс"
LANG_SHEET = "Языки"
OFFICE_SHEET = "Офисы"

# Обязательные колонки прайса. Колонки групп «С ин. N» и «На ин. N»
# читаются в том количестве, в каком они есть в листе. «Кратко» и «Поиск»
# необязательны, см. pricelist.py.
PRICE_HEADERS = ["Офис", "Тип услуги", "Документ", "Цена", "Ориентир", "Активна"]
# Шапка нового листа прайса для setup_book.py.
PRICE_TEMPLATE = [
    "Офис", "Тип услуги", "Документ", "Кратко", "Поиск", "Цена",
    "С ин. 1", "С ин. 2", "С ин. 3",
    "На ин. 1", "На ин. 2", "На ин. 3",
    "Ориентир", "Активна",
]
# «Офис» и «Название» необязательны: без офиса строка общая для всех,
# название показывается в поле языка вместо кода.
LANG_HEADERS = ["Язык", "Группа"]
LANG_TEMPLATE = ["Офис", "Язык", "Группа", "Название"]
OFFICE_HEADERS = ["Офис", "Рабочие дни", "Нерабочие даты"]
OFFICE_REQUIRED = ["Офис", "Рабочие дни"]



class SheetsError(Exception):
    """Любая ожидаемая проблема при работе с таблицей."""


class ReceiptWriteUnconfirmed(SheetsError):
    """Запись могла пройти, поэтому повторное добавление требует проверки."""


def _retry_receipt_read(read):
    for delay in (1, 2):
        try:
            return read()
        except (RequestConnectionError, Timeout):
            time.sleep(delay)
    return read()


def _text(value) -> str:
    """Текст для ячейки.

    Google при USER_ENTERED считает формулой всё, что начинается с
    = + - @, поэтому телефон «+7 (900)...» превращался в #ERROR!.
    Апостроф в начале заставляет принять значение как текст, в самой
    ячейке он не отображается.
    """
    text = "" if value is None else str(value)
    return "'" + text if text and text[0] in "=+-@" else text


def _to_int(value: str) -> int:
    """Число из ячейки. Пустая ячейка и мусор дают ноль.

    Ячейки читаются так, как их видит человек: «1 100» с неразрывным
    пробелом, «10%», пустая ячейка вместо нуля (см. sheet_style.py).
    Поэтому оставляем только цифры, знак и десятичную запятую.
    """
    if value is None:
        return 0
    text = re.sub(r"[^\d,.\-]", "", str(value)).replace(",", ".")
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        return 0


DAY_NAMES = ["понедельник", "вторник", "среда", "четверг", "пятница",
             "суббота", "воскресенье"]


def _separator(day: date) -> list[str]:
    """Строка-разделитель дня: «15.09.2026 · вторник» в колонке даты."""
    row = [""] * len(HEADERS)
    row[1] = f"{day.strftime(DATE_ONLY)} · {DAY_NAMES[day.weekday()]}"
    row[HEADERS.index("Тип строки")] = ROW_SEPARATOR
    return row


class Repo:
    """Доступ к книгам квитанций.

    books — словарь год: идентификатор книги, например
        {2027: "1hw2IT-...", 2026: "1AbC..."}
    current_year — год книги, в которую идёт запись.
    """

    def __init__(self, credentials_path: str, books: dict[int, str], current_year: int,
                 pending_path: str | None = None):
        if current_year not in books:
            raise SheetsError(f"В конфиге нет книги за {current_year} год")
        self._credentials_path = credentials_path
        self.books = books
        self.current_year = current_year
        self._client: gspread.Client | None = None
        self._spreadsheets: dict[str, gspread.Spreadsheet] = {}
        self._worksheets: dict[tuple[str, str], gspread.Worksheet] = {}
        self._headers_checked: set[tuple[str, str]] = set()
        # Журнал: лист в книге текущего года и локальный запас на случай сбоя.
        self._journal_sheet: gspread.Worksheet | None = None
        self._pending_path = pending_path
        self._pending_memory: list[list[str]] = []
        self.journal_delayed = False  # последняя запись в журнал отложена

    # --- подключение -------------------------------------------------

    @property
    def client(self) -> gspread.Client:
        if self._client is None:
            creds = Credentials.from_service_account_file(
                self._credentials_path, scopes=SCOPES
            )
            self._client = gspread.authorize(creds)
        return self._client

    def service_account_email(self) -> str | None:
        """Почта сервисного аккаунта из credentials.json."""
        try:
            with open(self._credentials_path, encoding="utf-8") as f:
                return json.load(f).get("client_email")
        except (OSError, json.JSONDecodeError):
            return None

    def _book(self, year: int) -> gspread.Spreadsheet:
        book_id = self.books.get(year)
        if not book_id:
            raise SheetsError(f"В конфиге нет книги за {year} год")
        if book_id not in self._spreadsheets:
            try:
                self._spreadsheets[book_id] = self.client.open_by_key(book_id)
            except gspread.exceptions.SpreadsheetNotFound as e:
                # Google отвечает 404 и когда книги нет, и когда её не видит
                # сервисный аккаунт, поэтому подсказываем оба варианта.
                raise SheetsError(
                    f"Книга за {year} год недоступна.\n"
                    f"Идентификатор: {book_id}\n"
                    f"Проверьте, что он верный и что книга расшарена "
                    f"на {self.service_account_email() or 'сервисный аккаунт'} "
                    f"с правом редактирования."
                ) from e
            except gspread.exceptions.GSpreadException as e:
                raise SheetsError(f"Не удалось открыть книгу за {year} год: {e}") from e
        return self._spreadsheets[book_id]

    def worksheet(self, office: str, year: int | None = None) -> gspread.Worksheet:
        year = year or self.current_year
        key = (str(year), office)
        if key not in self._worksheets:
            try:
                self._worksheets[key] = self._book(year).worksheet(office)
            except gspread.exceptions.WorksheetNotFound:
                raise SheetsError(
                    f"В книге за {year} год нет листа офиса «{office}»"
                ) from None
        ws = self._worksheets[key]
        if key not in self._headers_checked:
            self._check_headers(ws, year, office)
            self._headers_checked.add(key)
        return ws

    def _check_headers(self, ws: gspread.Worksheet, year: int, office: str) -> None:
        """Шапка должна совпадать с HEADERS. Иначе работать нельзя.

        Старый код при несовпадении молча подставлял индексы наугад,
        из-за чего деньги могли уехать не в ту колонку.
        """
        actual = [h.strip() for h in ws.row_values(1)]
        expected = HEADERS
        if actual[: len(expected)] == expected:
            return
        problems = []
        for i, name in enumerate(expected):
            got = actual[i] if i < len(actual) else ""
            if got != name:
                problems.append(f"колонка {i + 1}: ожидается «{name}», найдено «{got}»")
        raise SheetsError(
            f"Шапка листа «{office}» ({year}) не совпадает со схемой:\n"
            + "\n".join(problems[:10])
        )

    # --- номера ------------------------------------------------------

    def _column_a_and_b(self, ws: gspread.Worksheet) -> tuple[list[str], list[str]]:
        """Колонки № и Дата одним запросом.

        Колонка B нужна отдельно, потому что у строк-разделителей
        колонка A пустая и по ней не видно конца таблицы.
        """
        try:
            values = ws.batch_get(["A:A", "B:B"])
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось прочитать таблицу: {e}") from e
        col_a = [row[0] if row else "" for row in values[0]] if values else []
        col_b = [row[0] if row else "" for row in values[1]] if len(values) > 1 else []
        return col_a, col_b

    @staticmethod
    def _max_number(col_a: list[str]) -> int:
        numbers = [int(v) for v in col_a[1:] if str(v).strip().isdigit()]
        return max(numbers) if numbers else 0

    def next_number(self, office: str) -> int:
        """Следующий номер квитанции.

        При ошибке чтения выбрасывает исключение. Возврата к единице,
        из-за которого нумерация начиналась заново, здесь нет намеренно.
        """
        col_a, _ = self._column_a_and_b(self.worksheet(office))
        return self._max_number(col_a) + 1

    # --- запись ------------------------------------------------------

    def _row_for_service(self, receipt: Receipt, service, number: int) -> list[str]:
        r = receipt
        return [
            str(number),
            r.created_at.strftime(DATE_FORMAT),
            _text(r.name or "Не указано"),
            _text(r.phone or "Не указано"),
            _text(service.kind),
            _text(service.doc),
            _text(service.lang_from),
            _text(service.lang_to),
            str(service.price),
            str(service.qty),
            str(service.total),
            str(r.paid),
            str(r.cash),
            str(r.card),
            str(r.debt),
            r.ready_at.strftime(DATE_FORMAT) if r.ready_at else "",
            _text(r.manager),
            _text(r.comment),
            "" if r.debt else r.created_at.strftime(DATE_ONLY),
            STATUS_ACTIVE,
            str(r.discount_percent) if r.discount_percent else "",
            str(r.discount_amount) if r.discount_amount else "",
            str(r.subtotal),
            "",
            r.office,
            ROW_SERVICE,
            "",
            service.price_source,
        ]

    def save_receipt(self, receipt: Receipt) -> int:
        """Записывает квитанцию и возвращает присвоенный номер.

        Позицию строк считает сам Google через append_rows, поэтому
        затереть чужие данные невозможно. INSERT_ROWS добавляет строки
        в лист, если место кончилось.
        """
        def prepare():
            ws = self.worksheet(receipt.office)
            return ws, self._column_a_and_b(ws)

        try:
            ws, (col_a, col_b) = _retry_receipt_read(prepare)
        except (RequestConnectionError, Timeout) as e:
            raise SheetsError(
                "Связь с Google Таблицами прервалась до записи. "
                "Данные остались в форме. Проверьте подключение и повторите сохранение."
            ) from e
        number = self._max_number(col_a) + 1
        receipt.number = number

        rows: list[list[str]] = []
        separator = self._needs_separator(col_b, receipt.created_at.date())
        if separator:
            rows.append(_separator(receipt.created_at.date()))
        rows.extend(self._row_for_service(receipt, s, number) for s in receipt.services)

        try:
            first_row, last_row = self._append(ws, rows)
        except Exception as e:
            cause = e.__cause__
            if (isinstance(cause, gspread.exceptions.APIError)
                    and 400 <= cause.code < 500 and cause.code != 408):
                raise
            raise ReceiptWriteUnconfirmed(
                f"Google Таблицы не подтвердили запись квитанции № {number}. "
                "Проверьте строки по клиенту и времени в листе своего офиса, "
                "прежде чем повторять сохранение."
            ) from e
        # Создание в журнал не пишется: квитанция и так записана в листе
        # офиса, а журнал хранит только изменения.
        try:
            receipt.number = self._resolve_number_conflict(
                ws, number, first_row + int(separator), last_row)
        except Exception as e:
            raise ReceiptWriteUnconfirmed(
                f"Строки записаны, но проверить итоговый номер квитанции № {number} "
                "не удалось. Найдите запись по клиенту и времени в листе своего офиса "
                "перед повторным сохранением."
            ) from e
        finally:
            crm_sync.notify(self, receipt.office, self.current_year)
        self._decorate(ws, first_row, last_row, separator, receipt.number)
        return receipt.number

    # --- правка квитанции -------------------------------------------------

    def update_receipt(self, office: str, year: int, number: int,
                       new: Receipt, who: str) -> tuple[Receipt, list[Change]]:
        """Меняет существующую квитанцию и пишет в журнал, что было и что стало.

        Номер, дата создания и автор квитанции остаются прежними — кто
        правил, видно в журнале. Строки квитанции переписываются на месте:
        лишние услуги удаляются, новые вставляются сразу под квитанцией.
        Прежние значения не теряются — они в колонке «Было» журнала.
        Возвращает обновлённую квитанцию и список изменений (пустой —
        ничего не поменялось, в лист ничего не писали).
        """
        old, lines = self.find_receipt(office, number, year)
        if old.status == STATUS_VOIDED:
            raise SheetsError(f"Квитанция № {number} аннулирована, менять её нельзя")
        if lines != list(range(lines[0], lines[0] + len(lines))):
            raise SheetsError(
                f"Строки квитанции № {number} в листе идут не подряд ({lines}). "
                "Правка остановлена, чтобы не задеть чужие строки.")
        new.number, new.office, new.created_at = old.number, old.office, old.created_at
        new.manager, new.status = old.manager, old.status
        problems = new.validate()
        if problems:
            raise SheetsError("; ".join(problems))
        changes = receipt_changes(old, new)
        if not changes:
            return old, []

        ws = self.worksheet(office, year)
        idx = {name: i for i, name in enumerate(HEADERS)}
        paid_col = _a1_column(idx["Дата полной оплаты"] + 1)
        try:
            paid_before = ws.acell(f"{paid_col}{lines[0]}").value or ""
            # Дата полной оплаты: прежняя, если долга не было и нет; сегодня,
            # если долг закрыт этой правкой; пусто, если долг остался.
            if new.debt:
                paid_date = ""
            elif not old.debt and paid_before:
                paid_date = paid_before
            else:
                paid_date = datetime.now().strftime(DATE_ONLY)
            rows = [self._row_for_service(new, s, number) for s in new.services]
            for row in rows:
                row[idx["Дата полной оплаты"]] = paid_date

            last_col = _a1_column(len(HEADERS))
            common = min(len(lines), len(rows))
            ws.batch_update([{"range": f"A{lines[i]}:{last_col}{lines[i]}", "values": [rows[i]]}
                             for i in range(common)], value_input_option="USER_ENTERED")
            if len(rows) > len(lines):
                # Новые строки берут оформление строки квитанции над ними.
                ws.insert_rows(rows[common:], row=lines[-1] + 1,
                               value_input_option="USER_ENTERED", inherit_from_before=True)
            elif len(rows) < len(lines):
                ws.spreadsheet.batch_update({"requests": [{"deleteDimension": {"range": {
                    "sheetId": ws.id, "dimension": "ROWS",
                    "startIndex": lines[common] - 1, "endIndex": lines[-1]}}}]})
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось изменить квитанцию: {e}") from e

        self._decorate(ws, lines[0], lines[0] + len(rows) - 1, False, number)
        self._journal(journal_rows(CHANGED, office, year, number, changes, who))
        crm_sync.notify(self, office, year)
        return new, changes

    # --- журнал -------------------------------------------------------------

    def history(self, office: str, year: int, number: int) -> list[list[str]]:
        """Строки журнала по квитанции, от старых к новым."""
        values = self._journal_ws().get_all_values()[1:]
        return [row for row in values
                if len(row) >= 4 and row[1] == office and row[2] == str(year)
                and row[3] == str(number)]

    def flush_journal(self) -> int:
        """Досылает отложенные строки журнала. Возвращает, сколько осталось."""
        pending = self._read_pending()
        if pending:
            self._journal([])
            if not self._read_pending():
                for row in pending:
                    try:
                        crm_sync.notify(self, row[1], int(row[2]))
                    except (ValueError, IndexError):
                        pass
        return len(self._read_pending())

    def _journal_ws(self) -> gspread.Worksheet:
        """Лист «Журнал» книги текущего года. Нет — создаём и оформляем."""
        if self._journal_sheet is not None:
            return self._journal_sheet
        book = self._book(self.current_year)
        try:
            ws = book.worksheet(JOURNAL_SHEET)
        except gspread.exceptions.WorksheetNotFound:
            ws = book.add_worksheet(title=JOURNAL_SHEET, rows=1000, cols=len(JOURNAL_HEADERS))
            ws.update([JOURNAL_HEADERS], "A1")
            try:
                from sheet_style import journal_requests  # sheet_style импортирует этот модуль
                book.batch_update({"requests": journal_requests(ws.id)})
            except gspread.exceptions.GSpreadException as e:
                log.warning("Журнал создан, но не оформлен: %s", e)
        else:
            actual = [h.strip() for h in ws.row_values(1)]
            if actual[: len(JOURNAL_HEADERS)] != JOURNAL_HEADERS:
                raise SheetsError(
                    f"Шапка листа «{JOURNAL_SHEET}» не совпадает со схемой: "
                    f"ожидается {', '.join(JOURNAL_HEADERS)}")
        self._journal_sheet = ws
        return ws

    def _journal(self, rows: list[list[str]]) -> None:
        """Пишет строки журнала вместе с отложенными.

        Изменение к этому моменту уже в листе, поэтому сбой журнала не
        должен ни ронять операцию, ни вызывать её повтор. Строки, которые
        не удалось записать, сохраняются в локальный файл и досылаются при
        следующей записи — история не теряется.
        """
        batch = self._read_pending() + rows
        if not batch:
            return
        try:
            result = self._journal_ws().append_rows(
                batch, value_input_option="RAW",
                insert_data_option="INSERT_ROWS", table_range="A1")
        except Exception as e:  # noqa: BLE001 — сеть, квоты, права: всё откладываем
            self._write_pending(batch)
            self.journal_delayed = True
            log.error("Журнал не записан, строк отложено: %s. %s", len(batch), e)
            return
        self._write_pending([])
        self.journal_delayed = False
        self._style_journal_start(result)

    def _style_journal_start(self, result: dict) -> None:
        """Первая запись в пустой журнал копирует оформление шапки — переоформляем.

        Дальше строки вставляются под строками журнала и берут их оформление.
        """
        updated = (result or {}).get("updates", {}).get("updatedRange", "")
        numbers = re.findall(r"[A-Z]+(\d+)", updated.split("!")[-1])
        if not numbers or int(numbers[0]) != 2:
            return
        from sheet_style import journal_requests  # sheet_style импортирует этот модуль
        ws = self._journal_ws()
        try:
            meta = ws.spreadsheet.fetch_sheet_metadata(
                {"fields": "sheets(properties(sheetId,gridProperties),conditionalFormats)"})
            sheet = next(s for s in meta["sheets"] if s["properties"]["sheetId"] == ws.id)
            ws.spreadsheet.batch_update({"requests": journal_requests(
                ws.id, len(sheet.get("conditionalFormats", [])),
                sheet["properties"]["gridProperties"]["rowCount"])})
        except (gspread.exceptions.GSpreadException, StopIteration) as e:
            log.warning("Журнал не оформлен после первой записи: %s", e)

    def _read_pending(self) -> list[list[str]]:
        if not self._pending_path:
            return list(self._pending_memory)
        try:
            with open(self._pending_path, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return []
        except (OSError, json.JSONDecodeError) as e:
            log.error("Отложенный журнал не прочитан: %s", e)
            return []

    def _write_pending(self, rows: list[list[str]]) -> None:
        if not self._pending_path:
            self._pending_memory = list(rows)
            return
        try:
            if not rows:
                if os.path.exists(self._pending_path):
                    os.remove(self._pending_path)
                return
            temp = self._pending_path + ".tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
            os.replace(temp, self._pending_path)
        except OSError as e:
            self._pending_memory = list(rows)
            log.error("Отложенный журнал не сохранён на диск: %s", e)

    @staticmethod
    def _needs_separator(col_b: list[str], today: date) -> bool:
        # Дата ищется внутри текста: и в строке квитанции «15.09.2026 12:40»,
        # и в разделителе нового вида «15.09.2026 · вторник», и в старом
        # «--- 15.09.2026 ---».
        for value in reversed(col_b[1:]):
            found = re.search(r"\d{2}\.\d{2}\.\d{4}", str(value))
            if not found:
                continue
            try:
                return datetime.strptime(found.group(0), DATE_ONLY).date() != today
            except ValueError:
                continue
        return True

    def _append(self, ws: gspread.Worksheet, rows: list[list[str]]) -> tuple[int, int]:
        try:
            result = ws.append_rows(
                rows,
                value_input_option="USER_ENTERED",
                insert_data_option="INSERT_ROWS",
                table_range="A1",
            )
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось записать строки: {e}") from e
        updated = result["updates"]["updatedRange"]  # 'СП-1'!A125:AB127
        numbers = [int(n) for n in re.findall(r"[A-Z]+(\d+)", updated.split("!")[-1])]
        if not numbers:
            raise SheetsError("Google Таблицы не вернули диапазон записанных строк.")
        return numbers[0], numbers[-1]

    def _decorate(self, ws: gspread.Worksheet, first: int, last: int,
                  separator: bool, number: int) -> None:
        """Границы новых строк одним запросом, а для пустого листа — и оформление.

        Границы условным форматированием не рисуются, поэтому их ставим
        здесь: квитанция в тонкой рамке с плотным низом, разделитель дня —
        полоса с рамкой.

        Первая запись в пустой лист: Google копирует новым строкам
        оформление строки над ними, а в пустом листе это шапка — строка
        выходит тёмной и без формата дат. А правила раскраски, начинавшиеся
        со второй строки, при такой вставке уезжают вниз. Дальше строки
        вставляются внутрь уже оформленной области, поэтому это нужно
        только один раз в год на лист.
        """
        # sheet_style импортирует этот модуль, поэтому импорт здесь.
        from sheet_style import decoration_requests, first_write_requests
        rows = []
        start = first
        if separator:
            rows.append((first - 1, "разделитель", ""))
            start += 1
        rows += [(index - 1, "", str(number)) for index in range(start, last + 1)]
        try:
            requests = []
            if first == 2:
                meta = ws.spreadsheet.fetch_sheet_metadata(
                    {"fields": "sheets(properties(sheetId),conditionalFormats)"})
                sheet = next(s for s in meta["sheets"] if s["properties"]["sheetId"] == ws.id)
                requests += first_write_requests(
                    ws.id, len(sheet.get("conditionalFormats", [])), first - 1, last)
            requests += decoration_requests(ws.id, rows)
            ws.spreadsheet.batch_update({"requests": requests})
        except (gspread.exceptions.GSpreadException, RequestConnectionError, Timeout,
                StopIteration) as e:
            # Оформление — косметика, из-за него квитанцию терять нельзя.
            log.warning("Не удалось оформить первые строки листа %s: %s", ws.title, e)

    def _resolve_number_conflict(
        self, ws: gspread.Worksheet, number: int, first: int, last: int
    ) -> int:
        """Проверяет, что номер не выдан второй раз с другой машины."""
        col_a, _ = _retry_receipt_read(lambda: self._column_a_and_b(ws))
        duplicates = [
            i + 1
            for i, value in enumerate(col_a)
            if str(value).strip() == str(number) and not first <= i + 1 <= last
        ]
        if not duplicates:
            return number
        new_number = self._max_number(col_a) + 1
        log.warning("Номер %s занят, меняю на %s", number, new_number)
        ws.batch_update(
            [
                {"range": f"A{row}", "values": [[str(new_number)]]}
                for row in range(first, last + 1)
            ]
        )
        return new_number

    # --- долги -------------------------------------------------------

    def debts(self, office: str) -> list[Debt]:
        """Долги из текущей книги и из архивных, где они ещё остались."""
        result: list[Debt] = []
        for year in sorted(self.books, reverse=True):
            try:
                result.extend(self._debts_in_book(office, year))
            except SheetsError as e:
                log.warning("Книга %s пропущена: %s", year, e)
        return result

    def _debts_in_book(self, office: str, year: int) -> list[Debt]:
        ws = self.worksheet(office, year)
        try:
            data = ws.get_values(f"A2:{_a1_column(len(HEADERS))}")
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось прочитать книгу {year}: {e}") from e

        idx = {name: i for i, name in enumerate(HEADERS)}
        found: dict[str, Debt] = {}
        for row in data:
            row = row + [""] * (len(HEADERS) - len(row))
            if row[idx["Тип строки"]] == ROW_SEPARATOR:
                continue
            if row[idx["Статус"]] not in ("", STATUS_ACTIVE):
                continue
            debt = _to_int(row[idx["Долг"]])
            if debt <= 0:
                continue
            number = row[idx["№"]].strip()
            if not number.isdigit() or number in found:
                continue
            found[number] = Debt(
                number=int(number),
                year=year,
                office=office,
                created_at=row[idx["Дата заполнения"]],
                name=row[idx["ФИО Заказчика"]],
                phone=row[idx["Телефон"]],
                manager=row[idx["Менеджер"]],
                amount=debt,
                total=_to_int(row[idx["Сумма без скидки"]]),
            )
        return list(found.values())


    # --- поиск квитанции ------------------------------------------------

    def find_receipt(self, office: str, number: int,
                     year: int | None = None) -> tuple[Receipt, list[int]]:
        """Квитанция и номера её строк в листе."""
        year = year or self.current_year
        ws = self.worksheet(office, year)
        try:
            data = ws.get_values(f"A2:{_a1_column(len(HEADERS))}")
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось прочитать книгу {year}: {e}") from e

        idx = {name: i for i, name in enumerate(HEADERS)}
        rows, line_numbers = [], []
        for offset, row in enumerate(data, start=2):
            row = row + [""] * (len(HEADERS) - len(row))
            if row[idx["Тип строки"]] in (ROW_SEPARATOR, ROW_PAYMENT):
                continue
            if row[idx["№"]].strip() != str(number):
                continue
            rows.append(row)
            line_numbers.append(offset)
        if not rows:
            raise SheetsError(f"Квитанция № {number} в книге {year} не найдена")
        return self._receipt_from_rows(rows, office), line_numbers

    @staticmethod
    def _receipt_from_rows(rows: list[list[str]], office: str) -> Receipt:
        idx = {name: i for i, name in enumerate(HEADERS)}
        first = rows[0]

        def parse_date(text: str) -> datetime | None:
            for fmt in (DATE_FORMAT, DATE_ONLY):
                try:
                    return datetime.strptime(text.strip(), fmt)
                except ValueError:
                    continue
            return None

        services = [
            Service(
                kind=row[idx["Услуга"]],
                doc=row[idx["Документ"]],
                lang_from=row[idx["Язык с"]],
                lang_to=row[idx["Язык на"]],
                price=_to_int(row[idx["Цена"]]),
                qty=_to_int(row[idx["Кол-во"]]) or 1,
                price_source=row[idx["Источник цены"]] or PRICE_FROM_LIST,
            )
            for row in rows
        ]
        return Receipt(
            office=office or first[idx["Офис"]],
            manager=first[idx["Менеджер"]],
            name=first[idx["ФИО Заказчика"]],
            phone=first[idx["Телефон"]],
            comment=first[idx["Комментарий"]],
            services=services,
            created_at=parse_date(first[idx["Дата заполнения"]]) or datetime.now(),
            ready_at=parse_date(first[idx["Дата выполнения"]]),
            cash=_to_int(first[idx["Наличными"]]),
            card=_to_int(first[idx["Картой"]]),
            discount_percent=_to_int(first[idx["Скидка %"]]),
            discount_rub=(_to_int(first[idx["Скидка руб."]])
                          if _to_int(first[idx["Скидка %"]]) else None),
            number=_to_int(first[idx["№"]]),
            status=first[idx["Статус"]] or STATUS_ACTIVE,
        )

    # --- погашение долга ------------------------------------------------

    def settle_debt(self, debt: Debt, cash: int, card: int, who: str = "") -> Receipt:
        """Гасит долг и возвращает обновлённую квитанцию.

        Долг прошлого года закрывается в архивной книге, а деньги
        дополнительно попадают строкой погашения в текущую книгу, чтобы
        касса дня сходилась. Сумма услуги в такой строке нулевая:
        выручка уже учтена в том году, когда услугу оказали.
        """
        receipt, lines = self.find_receipt(debt.office, debt.number, debt.year)
        if receipt.status == STATUS_VOIDED:
            raise SheetsError(f"Квитанция № {debt.number} аннулирована")

        amount = cash + card
        if amount <= 0:
            raise SheetsError("Сумма погашения должна быть больше нуля")
        if amount > receipt.debt:
            raise SheetsError(
                f"Сумма больше долга: долг {receipt.debt} руб., вносится {amount}"
            )

        before = {"Наличными": receipt.cash, "Картой": receipt.card,
                  "Итого оплачено": receipt.paid, "Долг": receipt.debt}
        receipt.cash += cash
        receipt.card += card
        ws = self.worksheet(debt.office, debt.year)
        idx = {name: i + 1 for i, name in enumerate(HEADERS)}
        now = datetime.now()
        updates = []
        for line in lines:
            for column, value in (
                ("Итого оплачено", str(receipt.paid)),
                ("Наличными", str(receipt.cash)),
                ("Картой", str(receipt.card)),
                ("Долг", str(receipt.debt)),
                ("Дата полной оплаты",
                 "" if receipt.debt else now.strftime(DATE_ONLY)),
            ):
                cell = f"{_a1_column(idx[column])}{line}"
                updates.append({"range": cell, "values": [[value]]})
        try:
            ws.batch_update(updates, value_input_option="USER_ENTERED")
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось обновить квитанцию: {e}") from e

        if debt.year != self.current_year:
            self._add_payment_row(debt, receipt, cash, card, now)
        after = {"Наличными": receipt.cash, "Картой": receipt.card,
                 "Итого оплачено": receipt.paid, "Долг": receipt.debt}
        changes = [Change(name, money(before[name]), money(after[name]))
                   for name in before if before[name] != after[name]]
        self._journal(journal_rows(
            SETTLED, debt.office, debt.year, debt.number, changes, who or receipt.manager,
            comment=f"внесено {money(cash + card)} ₽: наличными {money(cash)}, картой {money(card)}",
            when=now))
        crm_sync.notify(self, debt.office, debt.year)
        if debt.year != self.current_year:
            crm_sync.notify(self, debt.office, self.current_year)
        return receipt

    def _add_payment_row(self, debt: Debt, receipt: Receipt,
                         cash: int, card: int, now: datetime) -> None:
        """Строка погашения в текущей книге."""
        ws = self.worksheet(debt.office)
        col_a, col_b = self._column_a_and_b(ws)
        number = self._max_number(col_a) + 1
        idx = {name: i for i, name in enumerate(HEADERS)}
        row = [""] * len(HEADERS)
        row[idx["№"]] = str(number)
        row[idx["Дата заполнения"]] = now.strftime(DATE_FORMAT)
        row[idx["ФИО Заказчика"]] = _text(receipt.name)
        row[idx["Телефон"]] = _text(receipt.phone)
        row[idx["Услуга"]] = "Погашение долга"
        row[idx["Документ"]] = f"Квитанция {debt.label}"
        row[idx["Сумма"]] = "0"
        row[idx["Итого оплачено"]] = str(cash + card)
        row[idx["Наличными"]] = str(cash)
        row[idx["Картой"]] = str(card)
        row[idx["Долг"]] = "0"
        row[idx["Менеджер"]] = _text(receipt.manager)
        row[idx["Дата полной оплаты"]] = now.strftime(DATE_ONLY)
        row[idx["Статус"]] = STATUS_PAYMENT
        row[idx["Офис"]] = debt.office
        row[idx["Тип строки"]] = ROW_PAYMENT
        row[idx["Исходная квитанция"]] = debt.label

        rows = []
        if self._needs_separator(col_b, now.date()):
            rows.append(_separator(now.date()))
        rows.append(row)
        first, last = self._append(ws, rows)
        self._decorate(ws, first, last, len(rows) > 1, number)

    # --- аннулирование --------------------------------------------------

    def void_receipt(self, office: str, number: int, year: int,
                     reason: str, manager: str) -> Receipt:
        """Помечает квитанцию аннулированной. Строки остаются на месте."""
        receipt, lines = self.find_receipt(office, number, year)
        if receipt.status == STATUS_VOIDED:
            raise SheetsError(f"Квитанция № {number} уже аннулирована")

        ws = self.worksheet(office, year)
        idx = {name: i + 1 for i, name in enumerate(HEADERS)}
        now = datetime.now()
        note = f"Аннулировал {manager}: {reason}".strip()
        comment = f"{receipt.comment}. {note}" if receipt.comment else note

        updates = []
        for line in lines:
            for column, value in (
                ("Статус", STATUS_VOIDED),
                ("Дата аннулирования", now.strftime(DATE_FORMAT)),
                ("Долг", "0"),
                ("Комментарий", _text(comment)),
            ):
                cell = f"{_a1_column(idx[column])}{line}"
                updates.append({"range": cell, "values": [[value]]})
        try:
            # Розовый фон и зачёркивание даёт условное форматирование по статусу.
            ws.batch_update(updates, value_input_option="USER_ENTERED")
        except gspread.exceptions.GSpreadException as e:
            raise SheetsError(f"Не удалось аннулировать квитанцию: {e}") from e
        changes = [Change("Статус", receipt.status or STATUS_ACTIVE, STATUS_VOIDED)]
        if receipt.debt:
            changes.append(Change("Долг", money(receipt.debt), "0"))
        receipt.status = STATUS_VOIDED
        self._journal(journal_rows(VOIDED, office, year, number, changes, manager,
                                   comment=reason, when=now))
        crm_sync.notify(self, office, year)
        return receipt

    # --- прайс и языки -----------------------------------------------

    def read_price_rows(self) -> list[dict[str, str]]:
        return self._read_dicts(PRICE_SHEET, PRICE_HEADERS)

    def read_language_rows(self) -> list[dict[str, str]]:
        return self._read_dicts(LANG_SHEET, LANG_HEADERS)

    def read_office_rows(self) -> list[dict[str, str]]:
        """Рабочие дни офисов. Листа нет — пустой список, будет пн-пт."""
        try:
            return self._read_dicts(OFFICE_SHEET, OFFICE_REQUIRED)
        except SheetsError as e:
            if f"нет листа «{OFFICE_SHEET}»" not in str(e):
                raise
            log.info("Листа «%s» нет, рабочие дни пн-пт", OFFICE_SHEET)
            return []

    def _read_dicts(self, title: str, expected: list[str]) -> list[dict[str, str]]:
        """Строки листа словарями по всем колонкам шапки.

        expected — колонки, без которых работать нельзя. Остальные
        колонки тоже попадают в словарь: так читаются группы прайса.
        """
        try:
            ws = self._book(self.current_year).worksheet(title)
        except gspread.exceptions.WorksheetNotFound:
            raise SheetsError(f"В книге нет листа «{title}»") from None
        values = ws.get_all_values()
        if not values:
            raise SheetsError(f"Лист «{title}» пуст")
        header = [h.strip() for h in values[0]]
        missing = [name for name in expected if name not in header]
        if missing:
            raise SheetsError(
                f"В листе «{title}» не хватает колонок: {', '.join(missing)}"
            )
        rows = []
        for row in values[1:]:
            row = row + [""] * (len(header) - len(row))
            rows.append({name: row[i].strip() for i, name in enumerate(header) if name})
        return rows


def _a1_column(index_1based: int) -> str:
    """1 -> A, 28 -> AB. Замена chr(65 + i), который ломался после Z."""
    letters = ""
    while index_1based:
        index_1based, rest = divmod(index_1based - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


