"""Модели данных. Здесь живут все расчёты сумм, скидок и долга.

Ни один модуль ниже не знает про Google Sheets, PDF и интерфейс.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

# Источник цены — попадает в таблицу отдельной колонкой,
# чтобы в отчёте отделять работу по прайсу от оценки менеджера.
PRICE_FROM_LIST = "прайс"
PRICE_MANUAL = "вручную"

# Итог со скидкой округляется вверх до этой суммы, чтобы клиенту не искать
# мелочь: 6200 со скидкой 10% — 5600, а не 5580.
DISCOUNT_ROUND = 100
currency = "руб."


def format_money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + f" {currency}"

# Тип строки в листе офиса.
ROW_SERVICE = "услуга"
ROW_SEPARATOR = "разделитель"
ROW_PAYMENT = "погашение"

# Статус квитанции.
STATUS_ACTIVE = "активна"
STATUS_VOIDED = "аннулирована"
STATUS_PAYMENT = "погашение"


@dataclass
class Service:
    """Одна услуга в квитанции."""

    kind: str  # Перевод, Бланк, Ксерокопия, Апостиль
    doc: str = ""
    lang_from: str = ""
    lang_to: str = ""
    price: int = 0
    qty: int = 1
    price_source: str = PRICE_MANUAL

    @property
    def total(self) -> int:
        return self.price * self.qty


@dataclass
class Receipt:
    """Квитанция целиком."""

    office: str
    manager: str
    name: str = ""
    phone: str = ""
    comment: str = ""
    services: list[Service] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.now)
    ready_at: datetime | None = None
    cash: int = 0
    card: int = 0
    discount_percent: int = 0
    number: int | None = None
    status: str = STATUS_ACTIVE
    # Скидка в рублях, как она записана в таблице. У квитанций, сохранённых
    # до округления, суммы при перепечатке и правке не должны меняться.
    discount_rub: int | None = None
    paid_at: datetime | None = None

    @property
    def subtotal(self) -> int:
        """Сумма по услугам до скидки."""
        return sum(s.total for s in self.services)

    @property
    def discount_amount(self) -> int:
        """Скидка в рублях: итог округляется вверх до DISCOUNT_ROUND.

        Округлённый итог не больше суммы без скидки, так что скидка
        никогда не бывает отрицательной.
        """
        if not self.discount_percent:
            return 0
        if self.discount_rub is not None:
            return self.discount_rub
        step = 100 * DISCOUNT_ROUND
        rounded = -(-self.subtotal * (100 - self.discount_percent) // step) * DISCOUNT_ROUND
        return self.subtotal - min(self.subtotal, rounded)

    @property
    def total(self) -> int:
        """Сумма к оплате после скидки."""
        return self.subtotal - self.discount_amount

    @property
    def paid(self) -> int:
        return self.cash + self.card

    @property
    def debt(self) -> int:
        """Долг. Переплата долгом не считается."""
        return max(0, self.total - self.paid)

    @property
    def overpaid(self) -> int:
        return max(0, self.paid - self.total)

    def validate(self) -> list[str]:
        """Возвращает список проблем. Пустой список — можно сохранять."""
        problems: list[str] = []
        if not self.services:
            problems.append("Не добавлено ни одной услуги")
        if self.cash < 0 or self.card < 0:
            problems.append("Суммы оплаты не могут быть отрицательными")
        if self.overpaid:
            problems.append(
                f"Оплата превышает сумму квитанции на {format_money(self.overpaid)}"
            )
        if not 0 <= self.discount_percent <= 100:
            problems.append("Скидка вне диапазона 0–100%")
        for s in self.services:
            if s.qty < 1:
                problems.append(f"Некорректное количество для «{s.doc or s.kind}»")
            if s.price < 0:
                problems.append(f"Некорректная цена для «{s.doc or s.kind}»")
        return problems


@dataclass
class Debt:
    """Строка списка долгов. Может относиться к архивной книге."""

    number: int
    year: int
    office: str
    created_at: str
    name: str
    phone: str
    manager: str
    amount: int
    total: int

    @property
    def label(self) -> str:
        return f"{self.year}-{self.number:04d}"
