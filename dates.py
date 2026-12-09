"""Срок готовности: разбор набранного руками и подпись по-человечески.

Менеджер пишет как привык, поэтому понимаем:
  «сегодня», «завтра», «послезавтра», сокращения от трёх букв («зав»);
  «пн» … «вс», «пятница»       — ближайший такой день после сегодня;
  «+3»                         — через три рабочих дня офиса;
  «15», «15.09», «15.09.26»    — число, месяц, год; прошедшее число
                                 означает следующий месяц или год;
  «14», «14:30», «1430»        — время, если оно идёт после дня;
  «14:30» одно                 — сегодня в это время.

Без времени берётся время, которое уже стоит в поле. Модуль не знает
про Qt, поэтому его легко проверить из консоли.
"""

from __future__ import annotations

from i18n import tr

import re
from datetime import date, datetime, time, timedelta

DISPLAY = "%d.%m.%Y %H:%M"

WORDS = {"сегодня": 0, "завтра": 1, "послезавтра": 2, "today": 0, "tomorrow": 1, "overmorrow": 2}
WEEKDAYS = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
# Начала названий дней недели. «по» — понедельник, «послезавтра»
# проверяется раньше и начинается с трёх букв.
WEEKDAY_PREFIXES = {"пн": 0, "по": 0, "вт": 1, "ср": 2, "чт": 3, "че": 3,
                    "пт": 4, "пя": 4, "сб": 5, "су": 5, "вс": 6, "во": 6,
                    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

_TIME = re.compile(r"(\d{1,2})[:.](\d{2})")
_HHMM = re.compile(r"(\d{2})(\d{2})")
_DATE = re.compile(r"(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2}|\d{4}))?")
_SHIFT = re.compile(r"\+(\d{1,3})")

EXAMPLE = "завтра 14 · 15.09 12:30 · +3 · пт 17"


def fmt(value: datetime) -> str:
    return value.strftime(DISPLAY)


def parse_time(text: str) -> time | None:
    text = text.strip()
    match = _TIME.fullmatch(text) or _HHMM.fullmatch(text)
    if match:
        hour, minute = int(match[1]), int(match[2])
    elif text.isdigit() and len(text) <= 2:
        hour, minute = int(text), 0
    else:
        return None
    if hour > 23 or minute > 59:
        return None
    return time(hour, minute)


def parse(text: str, now: datetime, default_time: time,
          calendar=None) -> datetime | None:
    """Дата и время из текста. None, если разобрать не удалось.

    calendar — рабочие дни офиса (offices.OfficeCalendar): с ним «+3»
    считается в рабочих днях. Слова и числа понимаются буквально.
    """
    tokens = text.lower().replace("day after tomorrow", "overmorrow").replace("ё", "е").replace(",", " ").split()
    if not tokens:
        return None
    day: date | None = None
    clock: time | None = None
    for token in tokens:
        if day is None and clock is None:
            shift = _SHIFT.fullmatch(token)
            if shift and calendar is not None:
                day = calendar.add_workdays(now.date(), int(shift[1]))
                continue
            found = _day(token, now.date())
            if found is not None:
                day = found
                continue
        # Время без дня понимаем только с двоеточием, иначе «15» было бы
        # неоднозначным: пятнадцатое число или три часа дня.
        if clock is None and (day is not None or ":" in token):
            found_time = parse_time(token)
            if found_time is not None:
                clock = found_time
                continue
        return None
    return datetime.combine(day or now.date(), clock or default_time)


def _day(token: str, today: date) -> date | None:
    if len(token) >= 3:
        for word, shift in WORDS.items():
            if word.startswith(token):
                return today + timedelta(days=shift)
    if token.isalpha():
        for prefix, weekday in WEEKDAY_PREFIXES.items():
            if token.startswith(prefix):
                return today + timedelta(days=(weekday - today.weekday()) % 7 or 7)
        return None

    match = _SHIFT.fullmatch(token)
    if match:
        return today + timedelta(days=int(match[1]))

    match = _DATE.fullmatch(token)
    if match:
        day, month, year = int(match[1]), int(match[2]), match[3]
        if year is None:
            found = _safe(lambda: date(today.year, month, day))
            if found is not None and found >= today:
                return found
            return _safe(lambda: date(today.year + 1, month, day))
        full_year = 2000 + int(year) if len(year) == 2 else int(year)
        return _safe(lambda: date(full_year, month, day))

    if token.isdigit() and len(token) <= 2:
        number = int(token)
        found = _safe(lambda: date(today.year, today.month, number))
        if found is not None and found >= today:
            return found
        month = today.month % 12 + 1
        year = today.year + (1 if month == 1 else 0)
        return _safe(lambda: date(year, month, number))
    return None


def _safe(build) -> date | None:
    try:
        return build()
    except ValueError:
        return None


def describe(value: datetime, now: datetime) -> str:
    """«Завтра · вт 15 сентября · 14:00»."""
    shift = (value.date() - now.date()).days
    relative = {-1: tr("Вчера"), 0: tr("Сегодня"), 1: tr("Завтра"), 2: tr("Послезавтра")}.get(shift)
    day = f"{tr(WEEKDAYS[value.weekday()])} {value.day} {tr(MONTHS[value.month - 1])}"
    if value.year != now.year:
        day += f" {value.year}"
    parts = [relative, day] if relative else [day]
    return " · ".join(parts + [f"{value:%H:%M}"])
