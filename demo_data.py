"""Fictional records for the credential-free demo."""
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


def receipts() -> list[Receipt]:
    return [
        Receipt(DEMO_OFFICE, "Менеджер демо", name="Демо-клиент А", cash=600,
                services=[Service("Перевод", "Паспорт", "EN", "RU", 1600)]),
        Receipt(DEMO_OFFICE, "Менеджер демо", name="Демо-клиент Б", card=1900,
                services=[Service("Перевод", "Свидетельство", "RU", "EN", 1900)]),
    ]
