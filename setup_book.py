"""Разовая подготовка книги квитанций.

Проставляет шапку на листах офисов, создаёт недостающие листы,
закрепляет первую строку и делает её жирной. Безопасен для повторного
запуска: переписывает только первую строку, данные не трогает.

Запуск:
    python setup_book.py              — проверить, ничего не менять
    python setup_book.py --apply      — записать шапки и оформить листы
    python setup_book.py --style      — только оформление (sheet_style.py)

Каждый январь при создании новой книги достаточно завести пустую
книгу, вписать её идентификатор в BOOK_ID и запустить с --apply.
"""

from __future__ import annotations

import sys

import gspread
from config import Config

from sheets import (HEADERS, LANG_HEADERS, LANG_SHEET, LANG_TEMPLATE, OFFICE_HEADERS,
                    OFFICE_REQUIRED, OFFICE_SHEET, PRICE_HEADERS, PRICE_SHEET,
                    PRICE_TEMPLATE, Repo)
from sheet_style import style_book

ROWS_ON_CREATE = 2000


def ensure_sheet(book: gspread.Spreadsheet, title: str, headers: list[str],
                 apply: bool) -> gspread.Worksheet | None:
    try:
        ws = book.worksheet(title)
    except gspread.exceptions.WorksheetNotFound:
        if not apply:
            print(f"{title}: листа нет, будет создан")
            return None
        ws = book.add_worksheet(title=title, rows=ROWS_ON_CREATE, cols=len(headers))
        print(f"{title}: лист создан")

    actual = [h.strip() for h in ws.row_values(1)]
    if actual[: len(headers)] == headers:
        print(f"{title}: шапка в порядке")
        return ws
    if not apply:
        print(f"{title}: шапку нужно переписать (сейчас {len(actual)} колонок)")
        return ws

    if ws.col_count < len(headers):
        ws.add_cols(len(headers) - ws.col_count)
    ws.update([headers], f"A1:{_col(len(headers))}1")
    ws.format(f"A1:{_col(len(headers))}1", {"textFormat": {"bold": True}})
    ws.freeze(rows=1)
    print(f"{title}: шапка записана")
    return ws


def ensure_reference_sheet(book: gspread.Spreadsheet, title: str, template: list[str],
                           required: list[str], apply: bool,
                           seed: list[list[str]] | None = None) -> None:
    """Справочный лист (прайс, офисы): колонки ищутся по названию.

    Существующую шапку не переписываем: в прайсе может быть другое число
    групп языков, и перезапись сдвинула бы подписи над ценами.
    """
    try:
        ws = book.worksheet(title)
    except gspread.exceptions.WorksheetNotFound:
        if not apply:
            print(f"{title}: листа нет, будет создан")
            return
        ws = book.add_worksheet(title=title, rows=200, cols=len(template))
        rows = [template] + (seed or [])
        ws.update(rows, f"A1:{_col(len(template))}{len(rows)}")
        ws.format(f"A1:{_col(len(template))}1", {"textFormat": {"bold": True}})
        ws.freeze(rows=1)
        print(f"{title}: лист создан")
        return
    header = [h.strip() for h in ws.row_values(1)]
    missing = [name for name in required if name not in header]
    if missing:
        print(f"{title}: не хватает колонок {', '.join(missing)} — добавьте вручную")
    else:
        print(f"{title}: шапка в порядке")


def _col(index_1based: int) -> str:
    letters = ""
    while index_1based:
        index_1based, rest = divmod(index_1based - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def main() -> None:
    apply = "--apply" in sys.argv
    config = Config.load()
    if config["mode"] != "sheets" or config.current_year not in config.books:
        raise SystemExit("Настройте Google Таблицы и книгу текущего года в приложении")
    repo = Repo(config.credentials_path, config.books, config.current_year)
    print("Сервисный аккаунт:", repo.service_account_email())
    book = repo.client.open_by_key(config.books[config.current_year])
    print(f"Книга: {book.title}\n")

    for office in config["offices"]:
        ensure_sheet(book, office, HEADERS, apply)
    ensure_reference_sheet(book, PRICE_SHEET, PRICE_TEMPLATE, PRICE_HEADERS, apply)
    ensure_reference_sheet(book, LANG_SHEET, LANG_TEMPLATE, LANG_HEADERS, apply)
    ensure_reference_sheet(
        book, OFFICE_SHEET, OFFICE_HEADERS, OFFICE_REQUIRED, apply,
        seed=[["*", "пн-пт", ""]])

    if apply or "--style" in sys.argv:
        print()
        for line in style_book(book, config["offices"]):
            print(line)
    if not apply and "--style" not in sys.argv:
        print("\nЭто был просмотр. Запустите с --apply, чтобы записать, "
              "или с --style, чтобы только оформить листы.")


if __name__ == "__main__":
    main()
