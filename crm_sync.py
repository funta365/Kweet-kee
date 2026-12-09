"""Durable notifications only; Google Sheets remains authoritative. No third-party dependencies."""
import json
from contextlib import contextmanager
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time
import urllib.request
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("CRM redirect refused")


class Outbox:
    def __init__(self, path, configuration, send=None, clock=time.time):
        self.path = str(path)
        self.config = configuration
        self.clock = clock
        self.send = send or self._send
        self.wake = threading.Event()
        self.status = "CRM: готово"
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS pending (office TEXT, year INTEGER, book TEXT, version INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, due REAL NOT NULL DEFAULT 0, PRIMARY KEY(office,year,book))")

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def enqueue(self, office, year, book):
        with self.connect() as c:
            c.execute("INSERT INTO pending(office,year,book,version) VALUES(?,?,?,1) ON CONFLICT(office,year,book) DO UPDATE SET version=version+1, attempts=0, due=0", (office, year, book))
        self.status = "CRM: ожидает отправки"
        self.wake.set()

    def _send(self, office, year, book):
        url = self.config.get("url", "")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("CRM requires HTTPS")
        client = next((c for c in self.config.get("clients", []) if c.get("office") == office and c.get("spreadsheet_id") == book), None)
        if not client or len(client.get("token", "")) < 32:
            raise ValueError("CRM office token not configured")
        data = json.dumps({"office": office, "year": year, "spreadsheetId": book}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", "Authorization": "Bearer " + client["token"]}, method="POST")
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=90) as response:
            result = json.loads(response.read(4096))
            if response.status != 200 or result.get("status") != "OK":
                raise RuntimeError("CRM import not complete")

    def flush_once(self):
        with self.connect() as c:
            rows = c.execute("SELECT office,year,book,version,attempts FROM pending WHERE due <= ? ORDER BY due LIMIT 10", (self.clock(),)).fetchall()
        for office, year, book, version, attempts in rows:
            try:
                self.send(office, year, book)
                with self.connect() as c:
                    c.execute("DELETE FROM pending WHERE office=? AND year=? AND book=? AND version=?", (office, year, book, version))
            except Exception as error:
                # Do not log URLs, credentials or response bodies.
                log.warning("CRM notification retained: %s", type(error).__name__)
                with self.connect() as c:
                    c.execute("UPDATE pending SET attempts=attempts+1,due=? WHERE office=? AND year=? AND book=? AND version=?", (self.clock() + min(300, 15 * 2 ** min(attempts, 5)), office, year, book, version))
        with self.connect() as c:
            count = c.execute("SELECT count(*) FROM pending").fetchone()[0]
        self.status = f"CRM: ожидает синхронизации ({count})" if count else "CRM: синхронизировано"

    def start(self):
        def run():
            while True:
                self.wake.clear()
                try:
                    self.flush_once()
                except Exception as error:
                    self.status = "CRM: ошибка очереди, сообщите руководителю"
                    log.error("CRM queue error: %s", type(error).__name__)
                self.wake.wait(15)
        threading.Thread(target=run, name="crm-outbox", daemon=True).start()


_outbox = None
_status = "CRM: не настроено"


def initialize(settings_path, outbox_path):
    global _outbox, _status
    if not settings_path or _outbox is not None:
        return
    try:
        configuration = json.loads(Path(settings_path).read_text(encoding="utf-8-sig"))
        _outbox = Outbox(outbox_path, configuration)
        _outbox.start()
    except Exception as error:
        _status = "CRM: ошибка настройки"
        log.error("CRM configuration error: %s", type(error).__name__)


def notify(repo, office, year):
    global _status
    try:
        if _outbox is not None:
            _outbox.enqueue(office, year, repo.books[year])
    except Exception as error:
        _status = "CRM: уведомление не сохранено, сообщите руководителю"
        log.error("CRM enqueue error: %s", type(error).__name__)


def status_text():
    if _status.startswith("CRM: уведомление"):
        return _status
    return _outbox.status if _outbox else _status
