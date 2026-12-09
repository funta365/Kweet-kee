"""Рабочие дни офисов.

Лист «Офисы» в книге: Офис · Рабочие дни · Нерабочие даты. Звёздочка
задаёт правило для всех, строка офиса его перекрывает — как в прайсе.
Поэтому новый офис или субботний график настраиваются в таблице, а не
в коде.

  Рабочие дни:     «пн-пт», «пн-сб», «пн-пт, вс»
  Нерабочие даты:  «01.01-08.01, 23.02, 08.03, 09.05» — без года
                   повторяются каждый год, с годом («04.11.2027») —
                   только в тот год. Даты строки «*» и строки офиса
                   складываются: общие праздники плюс свои.

Нет листа или пустая ячейка — пн-пт без праздников, чтобы программа
работала и с книгой, где лист ещё не заведён.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

log = logging.getLogger(__name__)

ANY_OFFICE = "*"
DAY_NAMES = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
DEFAULT_WORKDAYS = frozenset(range(5))
# Защита от зацикливания, если в листе объявят нерабочим весь год.
_LIMIT = 400

_DATE = re.compile(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2}|\d{4}))?")


@dataclass(frozen=True)
class OfficeCalendar:
    workdays: frozenset[int] = DEFAULT_WORKDAYS      # 0 — понедельник
    yearly: frozenset[tuple[int, int]] = frozenset()  # (месяц, день) каждый год
    dates: frozenset[date] = frozenset()              # конкретные даты

    def is_workday(self, day: date) -> bool:
        return (day.weekday() in self.workdays
                and (day.month, day.day) not in self.yearly
                and day not in self.dates)

    def next_workday(self, day: date) -> date:
        """Этот день, если рабочий, иначе ближайший рабочий после него."""
        for _ in range(_LIMIT):
            if self.is_workday(day):
                return day
            day += timedelta(days=1)
        return day

    def add_workdays(self, start: date, count: int) -> date:
        """Через count рабочих дней. Ноль — сегодня или ближайший рабочий."""
        day = self.next_workday(start)
        for _ in range(count):
            day = self.next_workday(day + timedelta(days=1))
        return day

    def workdays_between(self, start: date, target: date) -> int | None:
        """Сколько рабочих дней от start до target. None, если target нерабочий."""
        if target < start or not self.is_workday(target):
            return None
        for count in range(_LIMIT):
            day = self.add_workdays(start, count)
            if day == target:
                return count
            if day > target:
                return None
        return None


def parse_weekdays(text: str) -> frozenset[int]:
    """«пн-пт, сб» -> {0, 1, 2, 3, 4, 5}."""
    days: set[int] = set()
    for part in _parts(text):
        if "-" in part:
            first, last = (_weekday(p) for p in part.split("-", 1))
            day = first
            while True:
                days.add(day)
                if day == last:
                    break
                day = (day + 1) % 7
        else:
            days.add(_weekday(part))
    return frozenset(days)


def parse_dates(text: str) -> tuple[frozenset[tuple[int, int]], frozenset[date]]:
    """«01.01-08.01, 04.11.2027» -> ежегодные (месяц, день) и точные даты."""
    yearly: set[tuple[int, int]] = set()
    exact: set[date] = set()
    for part in _parts(text):
        first_text, _, last_text = part.partition("-")
        first = _day_month_year(first_text)
        last = _day_month_year(last_text) if last_text else first
        every_year = first[2] is None and last[2] is None
        # Для ежегодных берём високосный год, чтобы 29.02 был допустим.
        year = 2000 if every_year else (first[2] or last[2])
        start = _date(first[0], first[1], first[2] or year)
        end = _date(last[0], last[1], last[2] or year)
        if end < start:  # «30.12-08.01» переходит через Новый год
            end = _date(last[0], last[1], (last[2] or year) + 1)
        day = start
        while day <= end:
            if every_year:
                yearly.add((day.month, day.day))
            else:
                exact.add(day)
            day += timedelta(days=1)
    return frozenset(yearly), frozenset(exact)


class OfficeCalendars:
    """Правила всех офисов из листа «Офисы»."""

    def __init__(self, rows: dict[str, dict[str, str]]):
        self.rows = rows
        self.problems: list[str] = []

    @classmethod
    def from_rows(cls, rows: list[dict[str, str]]) -> "OfficeCalendars":
        by_office = {}
        for row in rows:
            office = row.get("Офис", "").strip() or ANY_OFFICE
            by_office[office] = row
        return cls(by_office)

    def for_office(self, office: str) -> OfficeCalendar:
        common = self.rows.get(ANY_OFFICE, {})
        own = self.rows.get(office, {})
        days_text = (own.get("Рабочие дни", "").strip()
                     or common.get("Рабочие дни", "").strip())
        workdays = DEFAULT_WORKDAYS
        if days_text:
            try:
                workdays = parse_weekdays(days_text) or DEFAULT_WORKDAYS
            except ValueError as e:
                self._problem(f"рабочие дни «{days_text}»: {e}")
        yearly: set[tuple[int, int]] = set()
        exact: set[date] = set()
        for row in (common, own):
            text = row.get("Нерабочие даты", "").strip()
            if not text:
                continue
            try:
                found_yearly, found_exact = parse_dates(text)
            except ValueError as e:
                self._problem(f"нерабочие даты «{text}»: {e}")
                continue
            yearly |= found_yearly
            exact |= found_exact
        return OfficeCalendar(workdays, frozenset(yearly), frozenset(exact))

    def _problem(self, text: str) -> None:
        log.warning("Лист «Офисы», %s", text)
        self.problems.append(text)


def _parts(text: str) -> list[str]:
    text = text.lower().replace("–", "-").replace("—", "-")
    text = re.sub(r"\s*-\s*", "-", text)
    return [part for part in re.split(r"[,;\s]+", text) if part]


def _weekday(token: str) -> int:
    key = token.strip()[:2]
    if key not in DAY_NAMES:
        raise ValueError(f"непонятный день недели «{token}», пишите пн, вт … вс")
    return DAY_NAMES.index(key)


def _day_month_year(token: str) -> tuple[int, int, int | None]:
    match = _DATE.fullmatch(token.strip())
    if not match:
        raise ValueError(f"непонятная дата «{token}», пишите 09.05 или 04.11.2027")
    year = match[3]
    if year is not None:
        year = 2000 + int(year) if len(year) == 2 else int(year)
    return int(match[1]), int(match[2]), year


def _date(day: int, month: int, year: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError(f"такой даты нет: {day:02d}.{month:02d}") from None
