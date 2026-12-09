"""Прайс и справочник языков.

Правила подстановки цены:
  * если в строке прайса заполнена колонка «Цена», берётся она
    независимо от языка — так работают бланки и ксерокопии;
  * иначе цена зависит от направления и группы языка: русский слева
    означает перевод на иностранный, русский справа — с иностранного;
  * строка офиса перекрывает строку со звёздочкой;
  * позиции, которой нет в прайсе, цена не подставляется вовсе,
    менеджер вводит её руками.

Необязательные колонки прайса:
  * «Кратко» — как документ печатается в квитанции, когда полное
    название не влезает в клетку («Св-во о рождении»);
  * «Поиск» — сокращения через запятую, по которым позицию находит
    поиск («СОР»). В таблицу данных всегда уходит полное название.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

RUSSIAN = "RU"
ANY_OFFICE = "*"

TO_FOREIGN = "на"
FROM_FOREIGN = "с"


@dataclass(frozen=True)
class PriceItem:
    office: str
    kind: str
    doc: str
    flat: int | None
    from_foreign: tuple[int | None, ...]
    to_foreign: tuple[int | None, ...]
    hint_only: bool = False  # цена «от», менеджер обязан подтвердить
    short: str = ""          # для печати в квитанции
    search: tuple[str, ...] = ()  # сокращения для поиска

    def price(self, direction: str, group: int) -> int | None:
        if self.flat is not None:
            return self.flat
        row = self.from_foreign if direction == FROM_FOREIGN else self.to_foreign
        if not 1 <= group <= len(row):
            return None
        return row[group - 1]


class PriceList:
    """Прайс с локальным кэшем на случай пропажи интернета."""

    def __init__(self, items: list[PriceItem], languages: dict[str, dict[str, int]],
                 names: dict[str, str] | None = None):
        self.items = items
        self.languages = languages
        self.names = names or {}   # код языка: название из листа «Языки»

    # --- загрузка ----------------------------------------------------

    @classmethod
    def from_rows(cls, price_rows: list[dict], lang_rows: list[dict]) -> "PriceList":
        items = []
        for row in price_rows:
            if row.get("Активна", "").strip().lower() in ("нет", "no", "0"):
                continue
            items.append(
                PriceItem(
                    office=row["Офис"].strip() or ANY_OFFICE,
                    kind=row["Тип услуги"].strip(),
                    doc=row["Документ"].strip(),
                    flat=_price(row["Цена"]),
                    from_foreign=_groups(row, "с"),
                    to_foreign=_groups(row, "на"),
                    hint_only=row.get("Ориентир", "").strip().lower() in ("да", "yes", "1"),
                    short=row.get("Кратко", "").strip(),
                    search=tuple(word for word in re.split(r"[,;\s]+", row.get("Поиск", ""))
                                 if word),
                )
            )
        # Группы языков могут отличаться по офисам: в Севастополе своё деление.
        # Колонки «Офис» в листе может не быть — тогда группы общие.
        languages: dict[str, dict[str, int]] = {ANY_OFFICE: {}}
        names: dict[str, str] = {}
        for row in lang_rows:
            code = row["Язык"].strip().upper()
            group = row["Группа"].strip()
            office = row.get("Офис", "").strip() or ANY_OFFICE
            if code and group.isdigit():
                languages.setdefault(office, {})[code] = int(group)
            name = row.get("Название", "").strip()
            if code and name:
                names[code] = name[:1].upper() + name[1:]
        return cls(items, languages, names)

    @classmethod
    def load_cache(cls, path: str) -> "PriceList | None":
        if not os.path.exists(path):
            return None
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            log.warning("Кэш прайса не прочитан: %s", e)
            return None
        return cls.from_rows(data.get("prices", []), data.get("languages", []))

    def save_cache(self, path: str, price_rows: list[dict], lang_rows: list[dict]) -> None:
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(
                    {"prices": price_rows, "languages": lang_rows},
                    f,
                    ensure_ascii=False,
                )
        except OSError as e:
            log.warning("Кэш прайса не сохранён: %s", e)

    # --- подбор цены -------------------------------------------------

    def group(self, office: str, code: str) -> int | None:
        """Группа языка в этом офисе, иначе общая."""
        own = self.languages.get(office, {})
        return own.get(code, self.languages.get(ANY_OFFICE, {}).get(code))

    def direction_and_group(self, lang_from: str, lang_to: str,
                            office: str = ANY_OFFICE) -> tuple[str, int] | None:
        """Направление и группа языка. None, если правило неприменимо."""
        a = (lang_from or "").strip().upper()
        b = (lang_to or "").strip().upper()
        if a == RUSSIAN and b and b != RUSSIAN:
            foreign, direction = b, TO_FOREIGN
        elif b == RUSSIAN and a and a != RUSSIAN:
            foreign, direction = a, FROM_FOREIGN
        else:
            return None
        group = self.group(office, foreign)
        if group is None:
            return None
        return direction, group

    def lookup(self, office: str, kind: str, doc: str,
               lang_from: str = "", lang_to: str = "") -> tuple[int | None, bool]:
        """Цена за единицу и признак «цена ориентировочная».

        Второе значение True означает строку прайса с ценой «от»:
        сумму подставляем, но менеджер обязан её подтвердить, а в
        таблицу услуга уходит с источником цены «вручную».
        """
        item = self._match(office, kind, doc)
        if item is None:
            return None, False
        if item.flat is not None:
            return item.flat, item.hint_only
        pair = self.direction_and_group(lang_from, lang_to, office)
        if pair is None:
            return None, False
        return item.price(*pair), item.hint_only

    def _match(self, office: str, kind: str, doc: str) -> PriceItem | None:
        kind = kind.strip().lower()
        doc = doc.strip().lower()
        exact = None
        common = None
        for item in self.items:
            if item.kind.lower() != kind or item.doc.lower() != doc:
                continue
            if item.office == office:
                exact = item
            elif item.office == ANY_OFFICE:
                common = item
        return exact or common

    def kinds(self, office: str) -> list[str]:
        """Типы услуг, встречающиеся в прайсе этого офиса."""
        found = {item.kind for item in self.items
                 if item.office in (office, ANY_OFFICE) and item.kind}
        return sorted(found)

    def documents(self, office: str, kind: str = "") -> list[tuple[str, str]]:
        """Позиции для автодополнения: пары «тип услуги, документ»."""
        seen: dict[tuple[str, str], None] = {}
        for item in self.items:
            if item.office not in (office, ANY_OFFICE):
                continue
            if kind and item.kind.lower() != kind.strip().lower():
                continue
            seen.setdefault((item.kind, item.doc), None)
        return sorted(seen, key=lambda pair: (pair[0], pair[1]))

    def short(self, doc: str) -> str:
        """Как печатать документ в квитанции: «Кратко» или полное название."""
        key = (doc or "").strip().lower()
        for item in self.items:
            if item.short and item.doc.lower() == key:
                return item.short
        return doc

    def aliases(self, doc: str) -> tuple[str, ...]:
        """Сокращения документа для поиска из всех строк прайса."""
        key = (doc or "").strip().lower()
        found: dict[str, None] = {}
        for item in self.items:
            if item.doc.lower() == key:
                found.update(dict.fromkeys(item.search))
        return tuple(found)


def _groups(row: dict, direction: str) -> tuple[int | None, ...]:
    """Цены по группам из колонок «С ин. 1», «На ин. 2» и так далее.

    Сколько групп, столько колонок в листе: где-то три, в Севастополе
    четыре. Номер группы берётся из названия колонки, а не из порядка.
    """
    found: dict[int, int | None] = {}
    for name, value in row.items():
        match = _GROUP_COLUMN.match(str(name).strip())
        if match and match[1].lower() == direction:
            found[int(match[2])] = _price(value)
    return tuple(found.get(n) for n in range(1, max(found, default=0) + 1))


_GROUP_COLUMN = re.compile(r"^(с|на)\s+ин\.?\s*(\d+)$", re.IGNORECASE)


def _price(value: str) -> int | None:
    text = str(value or "").strip().replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        return int(float(text))
    except ValueError:
        return None
