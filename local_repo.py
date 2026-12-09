"""SQLite storage for the same receipt and journal workflow as Sheets."""
from __future__ import annotations

from i18n import tr

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import date, datetime
from pathlib import Path

from history import CHANGED, SETTLED, VOIDED, journal_rows, receipt_changes
from models import STATUS_VOIDED, Debt, Receipt, Service


def _pack(receipt: Receipt) -> str:
    return json.dumps(asdict(receipt), ensure_ascii=False, default=datetime.isoformat)


def _unpack(payload: str) -> Receipt:
    fields = json.loads(payload)
    fields["services"] = [Service(**item) for item in fields["services"]]
    for key in ("created_at", "ready_at", "paid_at"):
        fields[key] = datetime.fromisoformat(fields[key]) if fields.get(key) else None
    return Receipt(**fields)


class LocalRepo:
    journal_delayed = False

    def __init__(self, path: Path, references: dict, start_number: int, samples=()):
        self.path = path
        self.refs = references
        self.start_number = start_number
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS receipts (office TEXT, year INTEGER, number INTEGER, "
                       "payload TEXT NOT NULL, PRIMARY KEY (office, year, number))")
            db.execute("CREATE TABLE IF NOT EXISTS journal (id INTEGER PRIMARY KEY, office TEXT, "
                       "year INTEGER, number INTEGER, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY)")
            if samples and db.execute("INSERT OR IGNORE INTO metadata VALUES ('demo_seeded')").rowcount:
                for receipt in samples:
                    self._insert(db, receipt)

    @contextmanager
    def _connection(self, write: bool = False):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _validate(self, receipt: Receipt) -> None:
        problems = receipt.validate()
        if problems:
            raise ValueError("; ".join(problems))

    def _insert(self, db, receipt: Receipt) -> int:
        self._validate(receipt)
        year = receipt.created_at.year
        previous = db.execute("SELECT MAX(number) FROM receipts WHERE office=? AND year=?",
                              (receipt.office, year)).fetchone()[0]
        number = self.start_number if previous is None else max(previous + 1, self.start_number)
        written = replace(receipt, number=number, paid_at=None if receipt.debt else receipt.created_at)
        db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)",
                   (written.office, year, number, _pack(written)))
        return number

    def save_receipt(self, receipt: Receipt) -> int:
        with self._connection(write=True) as db:
            number = self._insert(db, receipt)
        receipt.number = number
        receipt.paid_at = None if receipt.debt else receipt.created_at
        return number

    def _get(self, db, office: str, year: int, number: int) -> Receipt:
        row = db.execute("SELECT payload FROM receipts WHERE office=? AND year=? AND number=?",
                         (office, year, number)).fetchone()
        if row is None:
            raise ValueError(tr("Квитанция № {0} за {1} год не найдена").format(number, year))
        return _unpack(row[0])

    def find_receipt(self, office: str, number: int, year: int):
        with self._connection() as db:
            return self._get(db, office, year, number), []

    def _write(self, db, receipt: Receipt, year: int, action: str, changes, who: str, comment=""):
        key = (receipt.office, year, receipt.number)
        db.execute("UPDATE receipts SET payload=? WHERE office=? AND year=? AND number=?",
                   (_pack(receipt), *key))
        db.executemany("INSERT INTO journal (office, year, number, payload) VALUES (?, ?, ?, ?)",
                       [(*key, json.dumps(row, ensure_ascii=False))
                        for row in journal_rows(action, *key, changes, who, comment)])

    def update_receipt(self, office: str, year: int, number: int, new: Receipt, who: str):
        with self._connection(write=True) as db:
            old = self._active(db, office, year, number)
            updated = replace(new, number=number, office=office, created_at=old.created_at,
                              manager=old.manager, status=old.status)
            self._validate(updated)
            changes = receipt_changes(old, updated)
            if not changes:
                return old, []
            updated.paid_at = None if updated.debt else (old.paid_at or datetime.now())
            self._write(db, updated, year, CHANGED, changes, who)
            return updated, changes

    def _active(self, db, office, year, number):
        receipt = self._get(db, office, year, number)
        if receipt.status == STATUS_VOIDED:
            raise ValueError(tr("Квитанция № {0} аннулирована").format(number))
        return receipt

    def settle_debt(self, debt: Debt, cash: int, card: int, who: str):
        with self._connection(write=True) as db:
            old = self._active(db, debt.office, debt.year, debt.number)
            if min(cash, card) < 0 or not 0 < cash + card <= old.debt:
                raise ValueError(tr("Введите сумму от 1 до {0}").format(old.debt))
            receipt = replace(old, cash=old.cash + cash, card=old.card + card)
            receipt.paid_at = None if receipt.debt else datetime.now()
            self._write(db, receipt, debt.year, SETTLED, receipt_changes(old, receipt), who)
            return receipt

    def void_receipt(self, office: str, number: int, year: int, reason: str, manager: str):
        with self._connection(write=True) as db:
            old = self._active(db, office, year, number)
            receipt = replace(old, status=STATUS_VOIDED)
            self._write(db, receipt, year, VOIDED, [], manager, reason)
            return receipt

    def debts(self, office: str) -> list[Debt]:
        with self._connection() as db:
            rows = db.execute("SELECT year, payload FROM receipts WHERE office=? ORDER BY year, number",
                              (office,)).fetchall()
        return [Debt(r.number, year, office, r.created_at.strftime("%d.%m.%Y %H:%M"),
                     r.name, r.phone, r.manager, r.debt, r.total)
                for year, payload in rows if (r := _unpack(payload)).status != STATUS_VOIDED and r.debt]

    def history(self, office: str, year: int, number: int) -> list[list[str]]:
        with self._connection() as db:
            rows = db.execute("SELECT payload FROM journal WHERE office=? AND year=? AND number=? "
                              "ORDER BY id", (office, year, number)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def years(self, office: str) -> list[int]:
        with self._connection() as db:
            years = db.execute("SELECT DISTINCT year FROM receipts WHERE office=?", (office,))
            return sorted({date.today().year, *(row[0] for row in years)})

    def read_price_rows(self):
        return self.refs.get("prices", [])

    def read_language_rows(self):
        return self.refs.get("languages", [])

    def read_office_rows(self):
        return self.refs.get("calendars", [])

    def flush_journal(self) -> int:
        return 0
