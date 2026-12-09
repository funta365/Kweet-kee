"""Пресеты: сроки готовности и шаблоны услуг.

В офисе повторяются одни и те же сроки («заверение завтра к 12») и одни
и те же услуги («паспорт с узбекского»), поэтому менеджер сохраняет их
один раз и дальше выбирает кликом. Хранятся в presets.json рядом с
программой, отдельно по офисам.

Срок хранится относительно дня оформления в рабочих днях офиса:
«через 1 рабочий день к 12:00», а не конкретной датой. Цена в шаблоне только запасная: при выборе шаблона
она берётся из текущего прайса, чтобы подорожание не проходило мимо.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, time

from config import program_dir
from dates import WEEKDAYS
from models import Service
from offices import OfficeCalendar

log = logging.getLogger(__name__)

PRESETS_NAME = "presets.json"


@dataclass(frozen=True)
class DatePreset:
    """Срок в рабочих днях офиса.

    days=1 означает «следующий рабочий день»: в пятницу это понедельник,
    а в офисе с субботним графиком — суббота. Какие дни рабочие, решает
    лист «Офисы», а не пресет.
    """

    days: int   # через сколько рабочих дней от дня оформления
    at: str     # «ЧЧ:ММ»

    @property
    def clock(self) -> time:
        hour, minute = self.at.split(":")
        return time(int(hour), int(minute))

    def resolve(self, now: datetime, calendar: OfficeCalendar) -> datetime:
        return datetime.combine(calendar.add_workdays(now.date(), self.days), self.clock)

    def label(self, now: datetime, calendar: OfficeCalendar) -> str:
        """Подпись по фактической дате: в пятницу «Завтра» станет «Пн 21.09»."""
        day = calendar.add_workdays(now.date(), self.days)
        name = {0: "Сегодня", 1: "Завтра", 2: "Послезавтра"}.get((day - now.date()).days)
        if name is None:
            name = f"{WEEKDAYS[day.weekday()].capitalize()} {day:%d.%m}"
        return f"{name}, {self.at}"

    @property
    def rule(self) -> str:
        if self.days == 0:
            return f"В день оформления к {self.at}"
        return f"Через {self.days} раб. дн. к {self.at}"

    @classmethod
    def from_value(cls, value: datetime, now: datetime,
                   calendar: OfficeCalendar) -> "DatePreset | None":
        """Пресет из выбранного срока. None, если срок на нерабочий день."""
        days = calendar.workdays_between(now.date(), value.date())
        if days is None:
            return None
        return cls(days=days, at=f"{value:%H:%M}")


DEFAULT_DATES = [DatePreset(0, "17:00"), DatePreset(1, "12:00"), DatePreset(1, "17:00")]


@dataclass
class ServiceTemplate:
    name: str
    services: list[Service] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "name": self.name,
            "services": [
                {key: value for key, value in asdict(s).items() if key != "price_source"}
                for s in self.services
            ],
        }

    @classmethod
    def from_json(cls, data: dict) -> "ServiceTemplate":
        services = [
            Service(
                kind=str(item["kind"]),
                doc=str(item.get("doc", "")),
                lang_from=str(item.get("lang_from", "")),
                lang_to=str(item.get("lang_to", "")),
                price=int(item.get("price") or 0),
                qty=max(1, int(item.get("qty") or 1)),
            )
            for item in data.get("services", [])
        ]
        return cls(name=str(data["name"]), services=services)


class PresetStore:
    """presets.json: {"offices": {"СП-1": {"dates": [...], "templates": [...]}}}."""

    def __init__(self, path: str, data: dict):
        self.path = path
        self.data = data

    @classmethod
    def load(cls, path: str | None = None) -> "PresetStore":
        path = path or os.path.join(program_dir(), PRESETS_NAME)
        data: dict = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError) as e:
                log.error("Пресеты не прочитаны, беру стандартные: %s", e)
        return cls(path, data if isinstance(data, dict) else {})

    def _office(self, office: str) -> dict:
        return self.data.setdefault("offices", {}).setdefault(office, {})

    def dates(self, office: str) -> list[DatePreset]:
        raw = self._office(office).get("dates")
        if raw is None:
            return list(DEFAULT_DATES)
        presets = []
        for item in raw:
            try:
                preset = DatePreset(int(item["days"]), str(item["at"]))
                preset.clock  # проверка формата времени
            except (KeyError, TypeError, ValueError) as e:
                log.warning("Пропущен пресет срока %r: %s", item, e)
                continue
            presets.append(preset)
        return presets

    def set_dates(self, office: str, presets: list[DatePreset]) -> None:
        self._office(office)["dates"] = [asdict(p) for p in presets]
        self.save()

    def templates(self, office: str) -> list[ServiceTemplate]:
        templates = []
        for item in self._office(office).get("templates", []):
            try:
                templates.append(ServiceTemplate.from_json(item))
            except (KeyError, TypeError, ValueError) as e:
                log.warning("Пропущен шаблон %r: %s", item, e)
        return templates

    def set_templates(self, office: str, templates: list[ServiceTemplate]) -> None:
        self._office(office)["templates"] = [t.to_json() for t in templates]
        self.save()

    def save(self) -> None:
        """Пишем во временный файл и подменяем: сбой не испортит пресеты."""
        temp = self.path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            os.replace(temp, self.path)
        except OSError as e:
            log.error("Пресеты не сохранены: %s", e)
