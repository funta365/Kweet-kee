"""Fictional records for the credential-free demo."""
from copy import deepcopy

from models import Receipt, Service

DEMO_OFFICE = "Учебный офис"
DEMO_REFERENCES = {
    "prices": [
        {"Офис": "*", "Тип услуги": "Перевод", "Документ": "Паспорт", "Цена": "1600"},
        {"Офис": "*", "Тип услуги": "Перевод", "Документ": "Свидетельство", "Цена": "1900"},
        {"Офис": "*", "Тип услуги": "Ксерокопия", "Документ": "Документ", "Цена": "25"},
    ],
    "languages": [
        {"Язык": "RU", "Название": "Русский", "Группа": "1"},
        {"Язык": "EN", "Название": "Английский", "Группа": "1"},
    ],
    "calendars": [{"Офис": "*", "Рабочие дни": "пн-пт"}],
}

DEMO_PROFILE = {
    "mode": "demo", "business_name": "Демо-бюро", "offices": [DEMO_OFFICE],
    "office": DEMO_OFFICE, "office_addresses": {DEMO_OFFICE: ["Демонстрационные данные"]},
    "manager": "Менеджер демо", "references": DEMO_REFERENCES,
}


def demo_profile(language: str) -> dict:
    profile = deepcopy(DEMO_PROFILE)
    if language == "en":
        office = "Demo office"
        profile.update(office=office, offices=[office], manager="Demo manager",
                       office_addresses={office: ["Fictional demo data"]},
                       business_name="Demo bureau")
        for row, name in zip(profile["references"]["prices"],
                             ["Passport", "Certificate", "Document"]):
            row["Документ"] = name
    return profile


def receipts(office=DEMO_OFFICE) -> list[Receipt]:
    english = office == "Demo office"
    manager = "Demo manager" if english else "Менеджер демо"
    return [
        Receipt(office, manager, name="Demo customer A" if english else "Демо-клиент А", cash=600,
                services=[Service("Перевод", "Passport" if english else "Паспорт", "EN", "RU", 1600)]),
        Receipt(office, manager, name="Demo customer B" if english else "Демо-клиент Б", card=1900,
                services=[Service("Перевод", "Certificate" if english else "Свидетельство", "RU", "EN", 1900)]),
    ]
