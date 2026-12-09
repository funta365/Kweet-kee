"""Оформление книги квитанций.

Строки в листы офисов пишет программа, а смотрят на них люди, поэтому
вся раскраска сделана условным форматированием по данным, а не
покраской строк при записи:
  * каждая квитанция читается одним блоком — квитанции чередуются фоном,
    а реквизиты, повторённые в её второй и следующих строках (номер,
    клиент, оплата, срок), скрыты цветом фона. В ячейках они остаются:
    по ним программа ищет, гасит и аннулирует квитанцию, по ним же
    будут строиться отчёты;
  * цветные акценты: тип услуги — цветной чип, долг — красная плашка,
    «активна» — зелёная, наличные зелёным, карта синим, срок сегодня —
    оранжевым; аннулированная квитанция зачёркнута на розовом, строка
    погашения бирюзовая, разделитель дня — полоса;
  * нули в денежных колонках скрыты, суммы с разделителем тысяч;
  * служебные колонки (Офис, Тип строки, Исходная квитанция, Источник
    цены) свёрнуты в группу «+» над шапкой.

Условное форматирование охватывает колонки целиком, поэтому новые
строки раскрашиваются сами и запись квитанции не тратит лишних
запросов к Google. Порядок правил важен: Google применяет к ячейке
первое подходящее правило.

Применение: python setup_book.py --style. Повторный запуск безопасен —
старые правила удаляются и ставятся заново, данные не трогаются.

Форматы чисел и дат подобраны так, чтобы программа читала их обратно:
даты в том же виде, что пишет программа, а разбор чисел в sheets.py
понимает неразрывные пробелы и пустую ячейку вместо нуля.
"""

from __future__ import annotations

import gspread

from history import CHANGED, JOURNAL_HEADERS, JOURNAL_SHEET, SETTLED, VOIDED
from sheets import HEADERS, LANG_SHEET, OFFICE_SHEET, PRICE_SHEET

BRAND = "#1F5B7A"          # фирменный бирюзовый: шапка, номер, языки
HEADER_BG = BRAND
HEADER_FG = "#FFFFFF"
INK = "#1F2328"
MUTED = "#6B7680"
WHITE = "#FFFFFF"
BLOCK_SHADE = "#EEF6FA"   # фон чётных квитанций
DAY_BAND = "#4F7F99"      # разделитель дня: насыщенный, чтобы не сливался с квитанциями
DAY_INK = "#FFFFFF"
LINE = "#D3DCE3"          # тонкие границы ячеек квитанции
BLOCK_LINE = "#8FA5B5"    # низ квитанции — граница между квитанциями
DEBT_BG, DEBT_INK = "#FDE0DE", "#B71C1C"
ACTIVE_BG, ACTIVE_INK = "#E3F4E6", "#1E7A44"
CASH_INK = "#1E7A44"
CARD_INK = "#1565C0"
TODAY_INK = "#E65100"     # срок готовности сегодня
VOID_BG = "#FCEBEA"
VOID_INK = "#A0A6AC"
PAYMENT_BG = "#E0F2F1"    # строка погашения долга
OFFICE_TAB = BRAND
REFERENCE_TAB = "#9AA0A6"

# Цветные «чипы» типа услуги: начало названия → (текст, фон).
# «Перевод (заверение в Москве)» тоже начинается с «Перевод».
KIND_COLORS = [
    ("Перевод", "#0D47A1", "#E1EEFB"),
    ("Нотариус", "#6A1B9A", "#F1E6F8"),
    ("Апостиль", "#8A5300", "#FFF0D2"),
    ("Бланк", "#1B5E20", "#E3F3E4"),
    ("Ксерокопия", "#37474F", "#E9EDF0"),
    ("Доплата", "#BF360C", "#FDE9E1"),
    ("Погашение", "#00695C", "#D7F0EC"),
]

# Ширины колонок листа офиса в пикселях, по названию колонки.
WIDTHS = {
    "№": 52, "Дата заполнения": 118, "ФИО Заказчика": 190, "Телефон": 136,
    "Услуга": 110, "Документ": 210, "Язык с": 58, "Язык на": 62,
    "Цена": 72, "Кол-во": 58, "Сумма": 82, "Итого оплачено": 92,
    "Наличными": 88, "Картой": 80, "Долг": 76, "Дата выполнения": 118,
    "Менеджер": 110, "Комментарий": 190, "Дата полной оплаты": 100,
    "Статус": 104, "Скидка %": 66, "Скидка руб.": 78, "Сумма без скидки": 92,
    "Дата аннулирования": 118, "Офис": 60, "Тип строки": 92,
    "Исходная квитанция": 96, "Источник цены": 88,
}
MONEY = ["Цена", "Сумма", "Итого оплачено", "Наличными", "Картой", "Долг",
         "Скидка руб.", "Сумма без скидки"]
CENTERED = ["№", "Язык с", "Язык на", "Кол-во", "Статус", "Скидка %", "Офис"]
DATE_TIME = ["Дата заполнения", "Дата выполнения", "Дата аннулирования"]
DATE_ONLY = ["Дата полной оплаты"]
# Реквизиты квитанции: повторяются в каждой строке её услуг.
RECEIPT_LEVEL = ["№", "Дата заполнения", "ФИО Заказчика", "Телефон",
                 "Итого оплачено", "Наличными", "Картой", "Долг",
                 "Дата выполнения", "Менеджер", "Комментарий",
                 "Дата полной оплаты", "Статус", "Скидка %", "Скидка руб.",
                 "Сумма без скидки", "Дата аннулирования"]
TECHNICAL = ["Офис", "Тип строки", "Исходная квитанция", "Источник цены"]

# Ноль и пусто показываются одинаково — пустой ячейкой.
MONEY_PATTERN = '#,##0;-#,##0;""'
COL = {name: i for i, name in enumerate(HEADERS)}


def rgb(color: str) -> dict:
    return {key: int(color[i:i + 2], 16) / 255
            for key, i in (("red", 1), ("green", 3), ("blue", 5))}


def _letter(name: str) -> str:
    index = COL[name] + 1
    letters = ""
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def _grid(sheet_id: int, rows: tuple[int | None, int | None] = (None, None),
          cols: tuple[int | None, int | None] = (None, None)) -> dict:
    grid = {"sheetId": sheet_id}
    for key, value in (("startRowIndex", rows[0]), ("endRowIndex", rows[1]),
                       ("startColumnIndex", cols[0]), ("endColumnIndex", cols[1])):
        if value is not None:
            grid[key] = value
    return grid


def _cell(sheet_id, rows, cols, fmt: dict, fields: str) -> dict:
    return {"repeatCell": {"range": _grid(sheet_id, rows, cols),
                           "cell": {"userEnteredFormat": fmt}, "fields": fields}}


def _column(sheet_id: int, name: str, fmt: dict, fields: str,
            rows: tuple[int, int | None] = (1, None)) -> dict:
    """Формат колонки в строках rows (по умолчанию со второй до конца)."""
    return _cell(sheet_id, rows, (COL[name], COL[name] + 1), fmt, fields)


def _width(sheet_id: int, index: int, pixels: int, dimension: str = "COLUMNS") -> dict:
    return {"updateDimensionProperties": {
        "range": {"sheetId": sheet_id, "dimension": dimension,
                  "startIndex": index, "endIndex": index + 1},
        "properties": {"pixelSize": pixels}, "fields": "pixelSize"}}


def _header(sheet_id: int, columns: int) -> list[dict]:
    return [
        _cell(sheet_id, (0, 1), (0, columns), {
            "backgroundColor": rgb(HEADER_BG),
            "textFormat": {"foregroundColor": rgb(HEADER_FG), "bold": True, "fontSize": 10},
            "horizontalAlignment": "CENTER", "verticalAlignment": "MIDDLE",
            "wrapStrategy": "WRAP",
        }, "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment,"
           "verticalAlignment,wrapStrategy)"),
        {"updateDimensionProperties": {
            "range": {"sheetId": sheet_id, "dimension": "ROWS", "startIndex": 0, "endIndex": 1},
            "properties": {"pixelSize": 44}, "fields": "pixelSize"}},
    ]


def _rule(sheet_id: int, names: list[str] | None, formula: str, fmt: dict) -> dict:
    """Правило условного форматирования со второй строки до конца листа.

    names — колонки, к которым применяется правило; None — вся строка.
    Формула пишется для второй строки, Google сдвигает её сам.
    """
    if names is None:
        ranges = [_grid(sheet_id, (1, None), (0, len(HEADERS)))]
    else:
        ranges = [_grid(sheet_id, (1, None), (COL[n], COL[n] + 1)) for n in names]
    return {"ranges": ranges,
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": formula}]},
                            "format": fmt}}


def _text(color: str, bold: bool = False) -> dict:
    return {"textFormat": {"foregroundColor": rgb(color), "bold": bold}}


def _chip(ink: str, background: str) -> dict:
    return {"backgroundColor": rgb(background),
            "textFormat": {"foregroundColor": rgb(ink), "bold": True}}


def office_rules(sheet_id: int) -> list[dict]:
    """Правила по порядку: к ячейке применяется первое подходящее.

    Поэтому правила только с цветом текста идут парой — для чётной
    квитанции с её фоном и для нечётной, иначе они стёрли бы полосу.
    """
    a, t, z, o, m, n, p, e = (_letter(x) for x in (
        "№", "Статус", "Тип строки", "Долг", "Наличными", "Картой",
        "Дата выполнения", "Услуга"))
    even = f"ISEVEN(N(${a}2))"
    repeat = f'AND(${a}2<>"";${a}2=${a}1)'   # вторая и следующие строки квитанции
    shade = {"backgroundColor": rgb(BLOCK_SHADE)}

    def both(names, condition, fmt) -> list[dict]:
        return [_rule(sheet_id, names, f"=AND({condition};{even})", {**fmt, **shade}),
                _rule(sheet_id, names, f"={condition}", fmt)]

    rules = [
        _rule(sheet_id, None, f'=${z}2="разделитель"', {
            "backgroundColor": rgb(DAY_BAND), **_text(DAY_INK, bold=True)}),
        _rule(sheet_id, None, f'=${z}2="погашение"', {"backgroundColor": rgb(PAYMENT_BG)}),
        # Повторы реквизитов скрыты цветом: значения в ячейках остаются —
        # по ним программа ищет, гасит и аннулирует квитанцию.
        _rule(sheet_id, RECEIPT_LEVEL, f'=AND(${t}2="аннулирована";{repeat})', {
            "backgroundColor": rgb(VOID_BG), **_text(VOID_BG)}),
        _rule(sheet_id, None, f'=${t}2="аннулирована"', {
            "backgroundColor": rgb(VOID_BG),
            "textFormat": {"foregroundColor": rgb(VOID_INK), "strikethrough": True}}),
        _rule(sheet_id, RECEIPT_LEVEL, f"=AND({repeat};{even})", {**shade, **_text(BLOCK_SHADE)}),
        _rule(sheet_id, RECEIPT_LEVEL, f"={repeat}", _text(WHITE)),
        _rule(sheet_id, ["Долг"], f"=N(${o}2)>0", _chip(DEBT_INK, DEBT_BG)),
        _rule(sheet_id, ["Статус"], f'=${t}2="активна"', _chip(ACTIVE_INK, ACTIVE_BG)),
    ]
    for prefix, ink, background in KIND_COLORS:
        rules.append(_rule(sheet_id, ["Услуга"], f'=LEFT(${e}2;{len(prefix)})="{prefix}"',
                           _chip(ink, background)))
    rules += both(["Наличными"], f"N(${m}2)>0", _text(CASH_INK, bold=True))
    rules += both(["Картой"], f"N(${n}2)>0", _text(CARD_INK, bold=True))
    rules += both(["Дата выполнения"], f"AND(N(${p}2)>0;INT(${p}2)=TODAY())",
                  _text(TODAY_INK, bold=True))
    rules.append(_rule(sheet_id, None, f'=AND(${a}2<>"";{even})', shade))
    return rules


def data_rows_requests(sid: int, first: int, last: int) -> list[dict]:
    """Оформление строк данных с индекса first по last (не включая).

    Нужно и при оформлении листа, и после первой записи в пустой лист:
    Google копирует новой строке оформление строки над ней, а в пустом
    листе над ней шапка — строка становится тёмной и без формата дат.
    """
    rows = (first, last)
    columns = len(HEADERS)
    requests: list[dict] = []
    # Основа: снимает старую покраску строк, которую раньше ставила программа.
    requests.append(_cell(sid, rows, (0, columns), {
        "backgroundColor": rgb("#FFFFFF"),
        "textFormat": {"foregroundColor": rgb(INK), "fontSize": 10, "bold": False,
                       "strikethrough": False, "italic": False},
        "horizontalAlignment": "LEFT", "verticalAlignment": "MIDDLE",
        "wrapStrategy": "CLIP",
    }, "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment,"
       "verticalAlignment,wrapStrategy)"))

    for name in MONEY:
        requests.append(_column(sid, name, {
            "numberFormat": {"type": "NUMBER", "pattern": MONEY_PATTERN},
            "horizontalAlignment": "RIGHT"},
            "userEnteredFormat(numberFormat,horizontalAlignment)", rows))
    for name in DATE_TIME:
        requests.append(_column(sid, name, {
            "numberFormat": {"type": "DATE_TIME", "pattern": "dd.mm.yyyy hh:mm"},
            "horizontalAlignment": "CENTER"},
            "userEnteredFormat(numberFormat,horizontalAlignment)", rows))
    # В этой колонке и текст разделителя дня «24.09.2026 · четверг»: слева
    # и с перетеканием в пустую соседнюю ячейку, чтобы он не обрезался.
    requests.append(_column(sid, "Дата заполнения", {
        "horizontalAlignment": "LEFT", "wrapStrategy": "OVERFLOW_CELL"},
        "userEnteredFormat(horizontalAlignment,wrapStrategy)", rows))
    for name in DATE_ONLY:
        requests.append(_column(sid, name, {
            "numberFormat": {"type": "DATE", "pattern": "dd.mm.yyyy"},
            "horizontalAlignment": "CENTER"},
            "userEnteredFormat(numberFormat,horizontalAlignment)", rows))
    for name in CENTERED:
        requests.append(_column(sid, name, {"horizontalAlignment": "CENTER"},
                                "userEnteredFormat.horizontalAlignment", rows))
    requests.append(_column(sid, "Скидка %", {
        "numberFormat": {"type": "NUMBER", "pattern": '0"%";-0"%";""'}},
        "userEnteredFormat.numberFormat", rows))
    for name in ("Сумма", "ФИО Заказчика"):
        requests.append(_column(sid, name, {"textFormat": {"bold": True}},
                                "userEnteredFormat.textFormat.bold", rows))
    for name in ("№", "Язык с", "Язык на"):
        requests.append(_column(sid, name, {
            "textFormat": {"bold": True, "foregroundColor": rgb(BRAND)}},
            "userEnteredFormat(textFormat.bold,textFormat.foregroundColor)", rows))
    for name in TECHNICAL:
        requests.append(_column(sid, name, {
            "textFormat": {"foregroundColor": rgb(MUTED), "fontSize": 9}},
            "userEnteredFormat(textFormat.foregroundColor,textFormat.fontSize)", rows))
    requests.append({"updateDimensionProperties": {
        "range": {"sheetId": sid, "dimension": "ROWS", "startIndex": first, "endIndex": last},
        "properties": {"pixelSize": 26}, "fields": "pixelSize"}})
    return requests


def _border(style: str, color: str = LINE) -> dict:
    return {"style": style, "color": rgb(color)}


def decoration_requests(sid: int, rows: list[tuple[int, str, str]]) -> list[dict]:
    """Границы и высота строк по данным.

    Условное форматирование не умеет рисовать границы, поэтому их ставит
    программа при записи квитанции, а по старым строкам — setup_book --style.
    rows — (индекс строки с нуля, тип строки, номер квитанции) по порядку.
    Квитанция обводится тонкой линией, её низ — плотной: так квитанции
    отделены друг от друга. Верх блока не трогаем — это низ предыдущего.
    Разделитель дня — полоса с плотной рамкой и чуть выше обычной строки.
    """
    columns = (0, len(HEADERS))
    requests: list[dict] = []
    block: list[int] = []
    current = ""

    def flush() -> None:
        if block:
            thin = _border("SOLID")
            requests.append({"updateBorders": {
                "range": _grid(sid, (block[0], block[-1] + 1), columns),
                "left": thin, "right": thin, "innerHorizontal": thin, "innerVertical": thin,
                "bottom": _border("SOLID_MEDIUM", BLOCK_LINE)}})
            block.clear()

    for index, kind, number in rows:
        if kind == "разделитель":
            flush()
            band = _border("SOLID_MEDIUM", DAY_BAND)
            requests.append({"updateBorders": {
                "range": _grid(sid, (index, index + 1), columns),
                "top": band, "bottom": band, "left": band, "right": band,
                "innerVertical": {"style": "NONE"}}})
            requests.append({"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "ROWS",
                          "startIndex": index, "endIndex": index + 1},
                "properties": {"pixelSize": 30}, "fields": "pixelSize"}})
            continue
        if not number:
            flush()
            continue
        if block and (number != current or index != block[-1] + 1):
            flush()
        block.append(index)
        current = number
    flush()
    return requests


def first_write_requests(sid: int, rules_count: int, first: int, last: int) -> list[dict]:
    """После первой записи в пустой лист: оформление строк и правила заново.

    Строки вставляются прямо на место, где начинаются правила раскраски,
    и Google не расширяет их диапазон, а сдвигает вниз — первые строки
    остаются без раскраски. Поэтому правила ставятся заново со второй строки.
    """
    requests = [{"deleteConditionalFormatRule": {"sheetId": sid, "index": index}}
                for index in reversed(range(rules_count))]
    requests += data_rows_requests(sid, first, last)
    for index, rule in enumerate(office_rules(sid)):
        requests.append({"addConditionalFormatRule": {"rule": rule, "index": index}})
    return requests


def office_requests(sheet: dict) -> list[dict]:
    props = sheet["properties"]
    sid = props["sheetId"]
    rows = props["gridProperties"]["rowCount"]
    columns = len(HEADERS)
    requests: list[dict] = []

    for index in reversed(range(len(sheet.get("conditionalFormats", [])))):
        requests.append({"deleteConditionalFormatRule": {"sheetId": sid, "index": index}})

    requests += data_rows_requests(sid, 1, rows)
    requests += _header(sid, columns)
    for name, pixels in WIDTHS.items():
        requests.append(_width(sid, COL[name], pixels))

    requests.append({"updateSheetProperties": {
        "properties": {"sheetId": sid,
                       "gridProperties": {"frozenRowCount": 1, "frozenColumnCount": 3},
                       "tabColor": rgb(OFFICE_TAB)},
        "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount,tabColor"}})

    for index, rule in enumerate(office_rules(sid)):
        requests.append({"addConditionalFormatRule": {"rule": rule, "index": index}})

    # Служебные колонки — в свёрнутую группу. Повторно группу не создаём.
    first, last = COL[TECHNICAL[0]], COL[TECHNICAL[-1]] + 1
    group_range = {"sheetId": sid, "dimension": "COLUMNS", "startIndex": first, "endIndex": last}
    has_group = any(g["range"].get("startIndex") == first and g["range"].get("endIndex") == last
                    for g in sheet.get("columnGroups", []))
    if not has_group:
        requests.append({"addDimensionGroup": {"range": group_range}})
    requests.append({"updateDimensionGroup": {
        "dimensionGroup": {"range": group_range, "depth": 1, "collapsed": True},
        "fields": "collapsed"}})
    return requests


def reference_requests(sheet: dict) -> list[dict]:
    """Прайс, Языки, Офисы: шапка, закрепление, ширина по содержимому.

    Форматы чисел здесь не трогаем: прайс читается как текст.
    """
    props = sheet["properties"]
    sid = props["sheetId"]
    columns = props["gridProperties"]["columnCount"]
    return _header(sid, columns) + [
        {"updateSheetProperties": {
            "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1},
                           "tabColor": rgb(REFERENCE_TAB)},
            "fields": "gridProperties.frozenRowCount,tabColor"}},
        {"autoResizeDimensions": {"dimensions": {
            "sheetId": sid, "dimension": "COLUMNS", "startIndex": 0, "endIndex": columns}}},
    ]


JOURNAL_TAB = "#C77700"
JOURNAL_WIDTHS = [140, 60, 52, 84, 112, 130, 300, 300, 110, 260]
ACTION_COLORS = {
    CHANGED: ("#8A5300", "#FFF0D2"),
    SETTLED: ("#00695C", "#D7F0EC"),
    VOIDED: ("#B71C1C", "#FDE0DE"),
}


def journal_requests(sid: int, rules_count: int = 0, row_count: int = 1000) -> list[dict]:
    """Лист «Журнал»: шапка, ширины, цветная метка действия.

    «Было» серым, «Стало» жирным — глаз сразу видит новое значение.
    Основа строк сбрасывает фон, жирность и высоту: первые строки журнала,
    вставленные прямо под шапкой, копируют её оформление (см. Repo._journal).
    """
    col = {name: i for i, name in enumerate(JOURNAL_HEADERS)}
    columns = len(JOURNAL_HEADERS)
    requests = [{"deleteConditionalFormatRule": {"sheetId": sid, "index": index}}
                for index in reversed(range(rules_count))]
    requests.append(_cell(sid, (1, None), (0, columns), {
        "backgroundColor": rgb(WHITE),
        "textFormat": {"foregroundColor": rgb(INK), "fontSize": 10, "bold": False},
        "horizontalAlignment": "LEFT", "verticalAlignment": "MIDDLE", "wrapStrategy": "CLIP"},
        "userEnteredFormat(backgroundColor,textFormat,horizontalAlignment,"
        "verticalAlignment,wrapStrategy)"))
    requests.append({"updateDimensionProperties": {
        "range": {"sheetId": sid, "dimension": "ROWS", "startIndex": 1, "endIndex": row_count},
        "properties": {"pixelSize": 24}, "fields": "pixelSize"}})
    requests += _header(sid, columns)
    requests.append(_cell(sid, (1, None), (col["Было"], col["Было"] + 1), {
        "textFormat": {"foregroundColor": rgb(MUTED)}},
        "userEnteredFormat.textFormat.foregroundColor"))
    requests.append(_cell(sid, (1, None), (col["Стало"], col["Стало"] + 1), {
        "textFormat": {"bold": True}}, "userEnteredFormat.textFormat.bold"))
    for name in ("Офис", "Год", "Квитанция", "Действие"):
        requests.append(_cell(sid, (1, None), (col[name], col[name] + 1), {
            "horizontalAlignment": "CENTER"}, "userEnteredFormat.horizontalAlignment"))
    for index, pixels in enumerate(JOURNAL_WIDTHS):
        requests.append(_width(sid, index, pixels))
    requests.append({"updateSheetProperties": {
        "properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": 1},
                       "tabColor": rgb(JOURNAL_TAB)},
        "fields": "gridProperties.frozenRowCount,tabColor"}})
    action = chr(65 + col["Действие"])
    for index, (name, (ink, background)) in enumerate(ACTION_COLORS.items()):
        requests.append({"addConditionalFormatRule": {"index": index, "rule": {
            "ranges": [_grid(sid, (1, None), (col["Действие"], col["Действие"] + 1))],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA", "values": [
                {"userEnteredValue": f'=${action}2="{name}"'}]},
                "format": _chip(ink, background)}}}})
    return requests


def _existing_rows(book: gspread.Spreadsheet, sheet: dict) -> tuple[list, list]:
    """Строки листа для границ и старые разделители для обновления текста.

    Возвращает (строки для decoration_requests, обновления значений).
    Старый разделитель «--- 09.09.2026 ---» приводится к новому виду
    «09.09.2026 · среда» — программа понимает оба.
    """
    from datetime import datetime
    from sheets import DATE_ONLY, _separator

    title = sheet["properties"]["title"]
    number_col, date_col, kind_col = (_letter(n) for n in ("№", "Дата заполнения", "Тип строки"))
    numbers, dates, kinds = book.values_batch_get(
        [f"'{title}'!{number_col}2:{number_col}", f"'{title}'!{date_col}2:{date_col}",
         f"'{title}'!{kind_col}2:{kind_col}"])["valueRanges"]

    def column(block: dict) -> list[str]:
        return [row[0] if row else "" for row in block.get("values", [])]

    numbers, dates, kinds = column(numbers), column(dates), column(kinds)
    size = max(len(numbers), len(dates), len(kinds))
    rows, updates = [], []
    for offset in range(size):
        number = numbers[offset] if offset < len(numbers) else ""
        text = dates[offset] if offset < len(dates) else ""
        kind = kinds[offset] if offset < len(kinds) else ""
        rows.append((offset + 1, kind, number.strip()))
        if kind == "разделитель" and text.startswith("---"):
            try:
                day = datetime.strptime(text.strip("- "), DATE_ONLY).date()
            except ValueError:
                continue
            updates.append({"range": f"'{title}'!{date_col}{offset + 2}",
                            "values": [[_separator(day)[1]]]})
    return rows, updates


def style_book(book: gspread.Spreadsheet, offices: list[str]) -> list[str]:
    """Оформляет листы офисов и справочники. Возвращает отчёт по листам."""
    meta = book.fetch_sheet_metadata({"fields": (
        "sheets(properties(title,sheetId,gridProperties),conditionalFormats,columnGroups)")})
    report, requests, updates = [], [], []
    for sheet in meta["sheets"]:
        title = sheet["properties"]["title"]
        if title in offices:
            sid = sheet["properties"]["sheetId"]
            requests += office_requests(sheet)
            # Сначала снимаем все границы данных, потом рисуем по квитанциям.
            none = {"style": "NONE"}
            requests.append({"updateBorders": {
                "range": _grid(sid, (1, sheet["properties"]["gridProperties"]["rowCount"]),
                               (0, len(HEADERS))),
                "top": none, "bottom": none, "left": none, "right": none,
                "innerHorizontal": none, "innerVertical": none}})
            rows, fixes = _existing_rows(book, sheet)
            requests += decoration_requests(sid, rows)
            updates += fixes
            report.append(f"{title}: оформлен, квитанций обведено: "
                          f"{len({n for _, k, n in rows if n})}")
        elif title == JOURNAL_SHEET:
            requests += journal_requests(sheet["properties"]["sheetId"],
                                         len(sheet.get("conditionalFormats", [])),
                                         sheet["properties"]["gridProperties"]["rowCount"])
            report.append(f"{title}: оформлен")
        elif title in (PRICE_SHEET, LANG_SHEET, OFFICE_SHEET):
            requests += reference_requests(sheet)
            report.append(f"{title}: шапка и ширины")
    if requests:
        book.batch_update({"requests": requests})
    if updates:
        book.values_batch_update({"valueInputOption": "RAW", "data": updates})
        report.append(f"старых разделителей дня обновлено: {len(updates)}")
    return report
