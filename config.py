"""User settings and data paths for the standalone edition."""
from __future__ import annotations

from i18n import tr

import json
import os
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

DEFAULTS = {
    "ui_language": "", "mode": "", "business_name": "", "business_type": "Бюро переводов",
    "logo": "", "currency": "руб.", "receipt_title": "Квитанция",
    "receipt_copies": 2, "footer_paid": "", "footer_debt": "", "start_number": 1,
    "print_phone": True, "print_comment": True, "print_ready_at": True, "format_russian_phone": True,
    "office": "", "offices": [], "office_addresses": {}, "manager": "",
    "printer": "", "output_dir": "", "theme": "system", "accent": "",
    "price_pin": "", "books": {}, "credentials": "", "crm_config": "",
    "service_types": [], "language_service_types": [], "references": {},
}


def program_dir() -> str:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    path = Path(os.environ.get("KWEET_KEE_DATA_DIR") or base / "Kweet-kee-Standalone")
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


@dataclass
class Config:
    path: str
    data: dict

    @classmethod
    def load(cls) -> Config:
        path = Path(program_dir()) / "profile.json"
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not isinstance(saved, dict):
            raise ValueError(tr("Файл профиля должен содержать объект JSON"))
        return cls(str(path), {**deepcopy(DEFAULTS), **saved})

    def update(self, values: dict) -> None:
        path = Path(self.path)
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data = {**self.data, **saved, **values}
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as temp:
            pending = Path(temp.name)
            try:
                json.dump(data, temp, ensure_ascii=False, indent=2)
                temp.close()
                pending.replace(path)
            finally:
                temp.close()
                pending.unlink(missing_ok=True)
        self.data = {**self.data, **values}

    def __getitem__(self, key: str):
        return self.data[key]

    def __setitem__(self, key: str, value) -> None:
        self.update({key: value})

    @property
    def books(self) -> dict[int, str]:
        return {int(year): book for year, book in self["books"].items() if book}

    @property
    def current_year(self) -> int:
        return date.today().year

    @property
    def credentials_path(self) -> str:
        return self["credentials"]

    @property
    def output_dir(self) -> str:
        return self["output_dir"] or str(Path(program_dir()) / self["mode"] / "PDF")

    @property
    def addresses(self) -> dict[str, list[str]]:
        return self["office_addresses"]
