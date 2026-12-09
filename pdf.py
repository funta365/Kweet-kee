"""Генерация PDF квитанции.

Отличия от старого draw_receipt:
  * данные приходят объектом Receipt, а не берутся из self.services,
    поэтому повторная печать больше не требует подменять состояние окна;
  * в таблице появилась строка скидки, раньше итог не сходился с суммой
    строк выше и клиент это видел;
  * ограничение в шесть услуг снято, при большом списке уменьшается
    высота строк и кегль;
  * модуль ничего не знает про интерфейс и не показывает окон с ошибками;
  * документ печатается кратким названием из прайса (колонка «Кратко»),
    а что всё равно не влезает, переносится на вторую строку.
"""

from __future__ import annotations

import logging
import os
import sys

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

from models import Receipt, format_money

log = logging.getLogger(__name__)

REGULAR = "DejaVuSans"
BOLD = "DejaVuSans-Bold"
FONT_FILES = {REGULAR: "DejaVuSans.ttf", BOLD: "DejaVuSans-Bold.ttf"}

# Услуга, Документ, Язык с, Язык на, Цена, Кол-во, Сумма. В сумме 385.
COL_WIDTHS = [58, 116, 36, 41, 46, 36, 52]
CELL_PAD = 2
TABLE_X = 195
MIN_TABLE_ROWS = 6  # добиваем пустыми строками, чтобы бланк не «плавал»
DATE_FORMAT = "%d.%m.%Y %H:%M"
DATE_ONLY = "%d.%m.%Y"

_fonts_ready = False


def resource_path(name: str) -> str:
    """Путь к файлу, вложенному в сборку PyInstaller."""
    if getattr(sys, "frozen", False):
        return os.path.join(getattr(sys, "_MEIPASS", ""), name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


def register_fonts() -> None:
    global _fonts_ready
    if _fonts_ready:
        return
    for name, filename in FONT_FILES.items():
        pdfmetrics.registerFont(TTFont(name, resource_path(filename)))
    _fonts_ready = True


def make_filename(receipt: Receipt, suffix: str = "") -> str:
    """Имя файла квитанции без недопустимых символов."""
    name = (receipt.name or "Не указано").strip()
    for bad in '\\/:*?"<>|':
        name = name.replace(bad, "")
    name = name.replace(" ", "_")[:40] or "Без_имени"
    number = f"{receipt.number:04d}" if receipt.number else "б_н"
    tail = f"_{suffix}" if suffix else ""
    return f"Квитанция_{number}_{name}{tail}.pdf"


class ReceiptRenderer:
    """Рисует квитанцию в две половины листа A4.

    addresses — словарь код офиса: список строк адреса, тот же, что
    лежал в CONFIG["OFFICE_ADDRESSES"].
    """

    def __init__(self, addresses: dict[str, list[str]], logo_name: str = "", *,
                 business_name: str = "", business_type: str = "Бюро переводов",
                 title: str = "Квитанция", copies: int = 2, footer_paid: str = "",
                 footer_debt: str = "", print_phone: bool = True,
                 print_comment: bool = True, print_ready_at: bool = True):
        self.addresses = addresses
        self.logo_name = logo_name
        self.business_name = business_name
        self.business_type = business_type
        self.title = title
        self.copies = copies
        self.footer_paid = footer_paid
        self.footer_debt = footer_debt
        self.print_phone = print_phone
        self.print_comment = print_comment
        self.print_ready_at = print_ready_at
        # Как печатать документ; после загрузки прайса — PriceList.short.
        self.short_name = lambda doc: doc
        register_fonts()

    def render(self, receipt: Receipt, path: str) -> str:
        c = canvas.Canvas(path, pagesize=A4)
        width, height = A4
        half = height / 2
        self._draw_half(c, receipt, y_base=half, w=width, h=half)
        if self.copies == 2:
            c.setDash(2, 2)
            c.line(0, half, width, half)
            c.setDash()
            self._draw_half(c, receipt, y_base=0, w=width, h=half)
        c.save()
        log.info("Квитанция сохранена: %s", path)
        return path

    # --- половина листа ----------------------------------------------

    def _draw_half(self, c, receipt: Receipt, y_base: float, w: float, h: float) -> None:
        x = 0
        top = y_base + h

        self._draw_logo(c, x, top)
        self._draw_header(c, receipt, x, top, w)
        self._draw_address(c, receipt, x, top)
        self._draw_table(c, receipt, x, top)
        self._draw_fields(c, receipt, x, top, w)
        self._draw_footer(c, receipt, x, y_base, w)

    def _draw_logo(self, c, x: float, top: float) -> None:
        if not self.logo_name:
            return
        try:
            logo = ImageReader(self.logo_name)
            c.drawImage(logo, x + 10, top - 128, width=80,
                        mask="auto", preserveAspectRatio=True)
        except Exception as e:  # отсутствие логотипа не повод не печатать
            log.warning("Логотип не загружен: %s", e)

    def _draw_header(self, c, receipt: Receipt, x: float, top: float, w: float) -> None:
        number = f"{receipt.number:04d}" if receipt.number else "б/н"
        title = (f"{self.title} № {number} "
                 f"от {receipt.created_at.strftime(DATE_FORMAT)}")
        size = self._fit(c, title, BOLD, 14, sum(COL_WIDTHS) + 60)
        c.setFont(BOLD, size)
        c.drawCentredString(x + TABLE_X + sum(COL_WIDTHS) / 2, top - 50, title)
        c.setFont(REGULAR, self._fit(c, self.business_type, REGULAR, 16, 180))
        c.drawString(x + 10, top - 80, self.business_type)
        c.setFont(REGULAR, self._fit(c, self.business_name, REGULAR, 16, 180))
        c.drawString(x + 10, top - 95, self.business_name)

    def _draw_address(self, c, receipt: Receipt, x: float, top: float) -> None:
        lines = self.addresses.get(receipt.office, [])
        max_width = 180
        available = 105  # от начала блока адреса до блока полей
        size = 10
        wrapped = self._wrap_all(c, lines, size, max_width)
        while sum(len(part) for part in wrapped) * (size + 2) > available and size > 6:
            size -= 1
            wrapped = self._wrap_all(c, lines, size, max_width)
        c.setFont(REGULAR, size)
        y = top - 110
        for part in wrapped:
            for line in part:
                c.drawString(x + 10, y, line)
                y -= size + 2

    def _wrap_all(self, c, lines, size, max_width):
        return [self._wrap(c, line, REGULAR, size, max_width) for line in lines]

    # --- таблица услуг -----------------------------------------------

    def _draw_table(self, c, receipt: Receipt, x: float, top: float) -> None:
        head = ["Услуга", "Документ", "Язык с", "Язык на", "Цена", "Кол-во", "Сумма"]
        rows = [(head, BOLD)]
        for s in receipt.services:
            rows.append(([s.kind, self.short_name(s.doc) if s.doc else "", s.lang_from,
                           s.lang_to, format_money(s.price), str(s.qty), format_money(s.total)],
                         REGULAR))
        while len(rows) < MIN_TABLE_ROWS + 1:
            rows.append(([""] * 7, REGULAR))
        if receipt.discount_percent:
            rows.append(([f"Скидка {receipt.discount_percent}%", "", "", "", "", "",
                          format_money(-receipt.discount_amount)], REGULAR))
        rows.append((["", "", "", "", "", "Итого:", format_money(receipt.total)], BOLD))

        # При длинном списке ужимаем строки, чтобы таблица не залезла на поля.
        row_height = 15 if len(rows) <= 9 else max(10, int(135 / len(rows)))
        # Две строки в клетке помещаются только в строку обычной высоты.
        max_lines = 2 if row_height >= 14 else 1

        data, cells = [], []
        for r, (row, font) in enumerate(rows):
            line = []
            for col, text in enumerate(row):
                # Подпись скидки занимает шесть колонок, её не переносим.
                width = sum(COL_WIDTHS[:6]) if text.startswith("Скидка ") else COL_WIDTHS[col]
                text, size = self._cell(c, text, font, width, max_lines)
                line.append(text)
                cells.append((col, r, font, size))
            data.append(line)

        table = Table(data, colWidths=COL_WIDTHS, rowHeights=row_height)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.lightblue),
            ("GRID", (0, 0), (-1, -1), 1, colors.black),
            ("GRID", (0, -1), (4, -1), 0, colors.black),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), CELL_PAD),
            ("RIGHTPADDING", (0, 0), (-1, -1), CELL_PAD),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]
        if receipt.discount_percent:
            # Подпись скидки занимает шесть колонок, иначе не помещается.
            style += [
                ("SPAN", (0, -2), (5, -2)),
                ("ALIGN", (0, -2), (5, -2), "RIGHT"),
                ("RIGHTPADDING", (0, -2), (5, -2), 4),
            ]
        for col, r, font, size in cells:
            style.append(("FONT", (col, r), (col, r), font, size, size + 0.2))
        table.setStyle(TableStyle(style))

        height = row_height * len(data)
        table.wrapOn(c, 400, height)
        # 62 — зазор под заголовком, иначе таблица наезжает на него.
        table.drawOn(c, x + TABLE_X, top - 62 - height)

    # --- поля под таблицей -------------------------------------------

    def _draw_fields(self, c, receipt: Receipt, x: float, top: float, w: float) -> None:
        left = [
            ("ФИО заказчика:", receipt.name or "Не указано"),
            ("Принято авансом:", format_money(receipt.paid)),
            ("Наличные:", format_money(receipt.cash)),
            ("Дата и время выполнения:",
             receipt.ready_at.strftime(DATE_FORMAT) if receipt.ready_at else "-"),
            ("Дата полной оплаты:",
             "-" if receipt.debt else (receipt.paid_at or receipt.created_at).strftime(DATE_ONLY)),
            ("Комментарий:", receipt.comment or "-"),
        ]
        right = [
            ("Телефон:", receipt.phone or "Не указано"),
            ("Долг:", format_money(receipt.debt)),
            ("Карта:", format_money(receipt.card)),
            ("Менеджер:", receipt.manager),
        ]
        hidden = {label for label, enabled in [
            ("Телефон:", self.print_phone), ("Комментарий:", self.print_comment),
            ("Дата и время выполнения:", self.print_ready_at),
        ] if not enabled}
        left = [pair for pair in left if pair[0] not in hidden]
        right = [pair for pair in right if pair[0] not in hidden]

        c.setFont(BOLD, 10)
        left_label_w = max(c.stringWidth(label, BOLD, 10) for label, _ in left)
        right_label_w = max(c.stringWidth(label, BOLD, 10) for label, _ in right)
        left_value_x = x + 10 + left_label_w + 20
        right_value_x = x + 350 + right_label_w + 20

        self._draw_column(c, left, x + 10, left_value_x, top - 215,
                          x + 350 - left_value_x - 10)
        self._draw_column(c, right, x + 350, right_value_x, top - 215,
                          w - right_value_x - 20)

    def _draw_column(self, c, fields, label_x, value_x, y, max_width) -> None:
        for label, value in fields:
            c.setFont(BOLD, 10)
            c.drawString(label_x, y, label)
            c.setFont(REGULAR, 10)
            for line in self._wrap(c, str(value), REGULAR, 10, max_width):
                c.drawString(value_x, y, line)
                y -= 15
            y -= 5

    def _draw_footer(self, c, receipt: Receipt, x: float, y_base: float, w: float) -> None:
        custom = self.footer_debt if receipt.debt else self.footer_paid
        if custom:
            claim = [custom]
        elif receipt.debt:
            claim = [f"Заказ принят к выполнению. "
                     f"Ожидает полной оплаты, долг {format_money(receipt.debt)}."]
        else:
            claim = [
                "Вышеуказанные услуги, оказанные Исполнителем, выполнены надлежащим образом.",
                "Претензий со стороны Заказчика к Исполнителю не имеется. Заказ получен.",
            ]
        c.setFont(REGULAR, 8)
        y = y_base + 80
        lines = []
        for line in claim:
            lines.extend(self._wrap(c, line, REGULAR, 8, w - 20))
        for line in lines[:3]:
            c.drawString(x + 10, y, line)
            y -= 10

        c.line(x + 10, y_base + 20, x + 200, y_base + 20)
        c.line(x + 250, y_base + 20, x + 440, y_base + 20)
        c.setFont(REGULAR, 10)
        c.drawString(x + 10, y_base + 5, "Подпись клиента")
        c.drawString(x + 250, y_base + 5, "Подпись менеджера")

    # --- вспомогательное ---------------------------------------------

    @staticmethod
    def _wrap(c, text: str, font: str, size: int, max_width: float) -> list[str]:
        c.setFont(font, size)
        lines, current = [], ""
        for word in str(text).split():
            candidate = f"{current} {word}".strip()
            if c.stringWidth(candidate, font, size) <= max_width:
                current = candidate
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines or [""]

    def _cell(self, c, text: str, font: str, width: float, max_lines: int) -> tuple[str, float]:
        """Текст клетки и кегль: в строку от 8 до 7 pt, иначе в две строки.

        Что не влезает и так, обрезается многоточием: лучше «…», чем текст
        поверх соседней клетки.
        """
        room = width - 2 * CELL_PAD
        for size in (8, 7.5, 7):
            if c.stringWidth(text, font, size) <= room:
                return text, size
        if max_lines > 1:
            for size in (7, 6.5, 6):
                lines = self._wrap(c, text, font, size, room)
                if len(lines) <= max_lines and all(
                        c.stringWidth(line, font, size) <= room for line in lines):
                    return "\n".join(lines), size
        size = 6 if max_lines > 1 else 7
        lines = self._wrap(c, text, font, size, room)
        kept = lines[:max_lines]
        if len(lines) > max_lines:
            kept[-1] += " " + " ".join(lines[max_lines:])
        kept = [self._clip(c, line, font, size, room) for line in kept]
        return "\n".join(kept), size

    @staticmethod
    def _clip(c, text: str, font: str, size: float, room: float) -> str:
        if c.stringWidth(text, font, size) <= room:
            return text
        while text and c.stringWidth(text + "…", font, size) > room:
            text = text[:-1]
        return text.rstrip() + "…"

    @staticmethod
    def _fit(c, text: str, font: str, size: int, max_width: float) -> int:
        while size > 6 and c.stringWidth(str(text), font, size) > max_width:
            size -= 1
        return size
