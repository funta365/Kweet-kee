"""Журнал изменений квитанций.

Правка, погашение долга и аннулирование оставляют строки в листе
«Журнал»: одна строка на изменённое поле, «было» и «стало» текстом.
Создание квитанции в журнал не пишется — она и так записана в листе
офиса, а журнал без этого не разрастается. История при этом полная:
у первой правки в «Было» стоят исходные значения, поэтому квитанцию
можно восстановить на любой момент.

Модуль не знает ни про Google, ни про интерфейс: он только сравнивает
квитанции и собирает строки журнала. Пишет их sheets.Repo.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from models import Receipt, Service

JOURNAL_SHEET = "Журнал"
JOURNAL_HEADERS = ["Время", "Офис", "Год", "Квитанция", "Действие", "Поле",
                   "Было", "Стало", "Кто", "Комментарий"]
TIME_FORMAT = "%d.%m.%Y %H:%M:%S"

CHANGED = "изменена"
SETTLED = "погашение"
VOIDED = "аннулирована"

# Так программа пишет пустые ФИО и телефон в лист квитанций.
_EMPTY = "Не указано"


@dataclass(frozen=True)
class Change:
    field: str
    before: str
    after: str


def money(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def service_text(service: Service) -> str:
    """«Перевод · Паспорт · UZ→RU · 1 100 × 1»."""
    parts = [service.kind]
    if service.doc:
        parts.append(service.doc)
    if service.lang_from or service.lang_to:
        parts.append(f"{service.lang_from or '?'}→{service.lang_to or '?'}")
    parts.append(f"{money(service.price)} × {service.qty}")
    return " · ".join(parts)


def _clean(text: str) -> str:
    text = (text or "").strip()
    return "" if text == _EMPTY else text


def _when(value: datetime | None) -> str:
    return value.strftime("%d.%m.%Y %H:%M") if value else ""


# Поля квитанции, которые сравниваются при правке, в порядке журнала.
_FIELDS = [
    ("ФИО", lambda r: _clean(r.name)),
    ("Телефон", lambda r: _clean(r.phone)),
    ("Комментарий", lambda r: (r.comment or "").strip()),
    ("Дата выполнения", lambda r: _when(r.ready_at)),
    ("Скидка %", lambda r: str(r.discount_percent) if r.discount_percent else ""),
    ("Наличными", lambda r: money(r.cash)),
    ("Картой", lambda r: money(r.card)),
    ("Итого", lambda r: money(r.total)),
    ("Долг", lambda r: money(r.debt)),
]


def receipt_changes(old: Receipt, new: Receipt) -> list[Change]:
    """Что поменялось: поля квитанции и услуги по порядку.

    Услуга сравнивается целиком одной строкой: удалённая услуга остаётся
    в журнале в колонке «Было», добавленная — в «Стало».
    """
    changes = []
    for name, value in _FIELDS:
        before, after = value(old), value(new)
        if before != after:
            changes.append(Change(name, before, after))
    for index in range(max(len(old.services), len(new.services))):
        before = service_text(old.services[index]) if index < len(old.services) else ""
        after = service_text(new.services[index]) if index < len(new.services) else ""
        if before != after:
            changes.append(Change(f"Услуга {index + 1}", before, after))
    return changes


def journal_rows(action: str, office: str, year: int, number: int,
                 changes: list[Change], who: str, comment: str = "",
                 when: datetime | None = None) -> list[list[str]]:
    stamp = (when or datetime.now()).strftime(TIME_FORMAT)
    changes = changes or [Change("", "", "")]
    return [[stamp, office, str(year), str(number), action,
             c.field, c.before, c.after, who, comment] for c in changes]
