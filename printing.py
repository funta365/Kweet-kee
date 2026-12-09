"""Печать PDF под Windows.

Старый код вызывал os.startfile(path, "print"). Это работает только
если у программы по умолчанию для PDF зарегистрирован глагол «print»
в реестре. У Edge, Chrome и части читалок его нет, отсюда сообщение
«не найдены программы для печати».

Здесь цепочка вариантов, сверху вниз:
  1. SumatraPDF, положенный рядом с программой — работает всегда,
     не открывает окон, умеет печатать на выбранный принтер;
  2. глагол «print» через pywin32;
  3. os.startfile(path, "print") как последний автоматический шанс;
  4. открыть PDF в просмотрщике, чтобы менеджер нажал Ctrl+P.

Ни один вариант не должен ронять программу: результат возвращается
объектом, а не исключением.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import dataclass

log = logging.getLogger(__name__)

SUMATRA_NAMES = ("SumatraPDF.exe", "SumatraPDF-portable.exe")

# Способы печати, для сообщений в интерфейсе.
BY_SUMATRA = "sumatra"
BY_SHELL = "shell"
BY_STARTFILE = "startfile"
BY_MANUAL = "manual"


@dataclass
class PrintResult:
    ok: bool
    method: str
    message: str

    @property
    def needs_user_action(self) -> bool:
        """PDF открылся в просмотрщике, печатать нужно руками."""
        return self.ok and self.method == BY_MANUAL


def program_dir() -> str:
    """Папка рядом с exe, а в разработке — папка с исходниками."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def find_sumatra() -> str | None:
    """SumatraPDF рядом с программой или внутри сборки.

    PyInstaller 6 кладёт вложенные файлы в папку _internal, а не рядом с
    exe, поэтому смотрим в обоих местах.
    """
    folders = [program_dir()]
    if getattr(sys, "_MEIPASS", None):
        folders.append(sys._MEIPASS)
    for folder in folders:
        for name in SUMATRA_NAMES:
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                return path
    return None


def _has_win32() -> bool:
    try:
        import win32print  # noqa: F401
        return True
    except ImportError:
        return False


def list_printers() -> list[str]:
    """Список принтеров. Пустой, если pywin32 недоступен."""
    try:
        import win32print
    except ImportError:
        return []
    try:
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return [p[2] for p in win32print.EnumPrinters(flags)]
    except Exception as e:  # драйвер принтера может выкинуть что угодно
        log.warning("Не удалось получить список принтеров: %s", e)
        return []


def default_printer() -> str | None:
    try:
        import win32print

        return win32print.GetDefaultPrinter()
    except Exception:
        return None


def print_pdf(path: str, printer: str | None = None, copies: int = 1) -> PrintResult:
    """Печатает PDF, перебирая доступные способы."""
    if not os.path.isfile(path):
        return PrintResult(False, "", f"Файл не найден: {path}")

    printers = list_printers()
    if printers == [] and _has_win32():
        # Принтеров в системе нет — печатать нечем, сразу открываем файл.
        return _open_for_manual_print(path)
    if printer and printers and printer not in printers:
        log.warning("Принтер «%s» не найден, печатаю на принтер по умолчанию", printer)
        printer = None

    sumatra = find_sumatra()
    if sumatra:
        result = _print_with_sumatra(sumatra, path, printer, copies)
        if result.ok:
            return result
        log.warning("SumatraPDF не отработала: %s", result.message)

    if _print_with_shell(path):
        return PrintResult(True, BY_SHELL, "Отправлено на принтер по умолчанию")

    if _print_with_startfile(path):
        return PrintResult(True, BY_STARTFILE, "Отправлено на принтер по умолчанию")

    return _open_for_manual_print(path)


def _print_with_sumatra(
    sumatra: str, path: str, printer: str | None, copies: int
) -> PrintResult:
    args = [sumatra, "-silent", "-exit-when-done"]
    if printer:
        args += ["-print-to", printer]
    else:
        args += ["-print-to-default"]
    if copies > 1:
        args += ["-print-settings", f"{copies}x"]
    args.append(path)
    try:
        completed = subprocess.run(
            args,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=25,
            capture_output=True,
        )
    except subprocess.TimeoutExpired:
        return PrintResult(False, BY_SUMATRA,
                           "SumatraPDF не ответила за 25 секунд")
    except OSError as e:
        return PrintResult(False, BY_SUMATRA, str(e))
    if completed.returncode != 0:
        return PrintResult(False, BY_SUMATRA, f"код возврата {completed.returncode}")
    where = printer or "принтер по умолчанию"
    return PrintResult(True, BY_SUMATRA, f"Отправлено на {where}")


def _print_with_shell(path: str) -> bool:
    try:
        import win32api
    except ImportError:
        return False
    try:
        win32api.ShellExecute(0, "print", path, None, os.path.dirname(path), 0)
        return True
    except Exception as e:
        log.warning("ShellExecute print не сработал: %s", e)
        return False


def _print_with_startfile(path: str) -> bool:
    if not hasattr(os, "startfile"):
        return False
    try:
        os.startfile(path, "print")
        return True
    except OSError as e:
        log.warning("os.startfile print не сработал: %s", e)
        return False


def _open_for_manual_print(path: str) -> PrintResult:
    """Последний вариант: открыть файл и попросить нажать Ctrl+P."""
    try:
        if hasattr(os, "startfile"):
            os.startfile(path)
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError as e:
        return PrintResult(False, BY_MANUAL, f"Не удалось открыть файл: {e}")
    return PrintResult(
        True,
        BY_MANUAL,
        "Автоматическая печать недоступна. Квитанция открыта, нажмите Ctrl+P.",
    )
