"""Фоновое выполнение задач.

В старом коде поток только клал задачу в очередь, а выполнял её
process_queue в главном потоке Tk. Поэтому все запросы к Google Sheets
шли по UI-потоку, и окно замирало на несколько секунд.

Здесь наоборот: работу делает рабочий поток, а главный поток лишь
забирает готовые результаты и вызывает колбэки. Класс не знает ни про
tkinter, ни про Qt, поэтому переживёт смену интерфейса: достаточно
дёргать poll() из after() или из QTimer.

Рабочий поток один намеренно. Он выстраивает обращения к таблице в
очередь, и две операции не могут пересечься на одном листе.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Callable

log = logging.getLogger(__name__)


@dataclass
class Task:
    func: Callable[[], Any]
    on_success: Callable[[Any], None]
    on_error: Callable[[Exception], None] | None = None
    on_finally: Callable[[], None] | None = None
    name: str = ""
    retries: int = 0
    retry_delay: float = 1.5


@dataclass
class _Done:
    task: Task
    result: Any = None
    error: Exception | None = None


class TaskRunner:
    """Очередь фоновых задач с доставкой результатов в поток интерфейса."""

    def __init__(self) -> None:
        self._todo: queue.Queue[Task | None] = queue.Queue()
        self._done: queue.Queue[_Done] = queue.Queue()
        self._running = 0
        self._lock = threading.Lock()
        self._worker = threading.Thread(target=self._loop, daemon=True, name="tasks")
        self._worker.start()

    # --- со стороны интерфейса ---------------------------------------

    def submit(
        self,
        func: Callable[[], Any],
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None] | None = None,
        on_finally: Callable[[], None] | None = None,
        name: str = "",
        retries: int = 0,
    ) -> None:
        """Ставит задачу в очередь. Возвращается сразу."""
        with self._lock:
            self._running += 1
        self._todo.put(
            Task(
                func=func,
                on_success=on_success,
                on_error=on_error,
                on_finally=on_finally,
                name=name or getattr(func, "__name__", "task"),
                retries=retries,
            )
        )

    @property
    def busy(self) -> bool:
        """Есть ли незавершённые задачи. Годится для блокировки кнопок."""
        with self._lock:
            return self._running > 0

    def poll(self) -> int:
        """Вызывать из потока интерфейса. Разбирает готовые результаты.

        Колбэк выполняется ровно один раз: успех либо ошибка. В старом
        коде исключение внутри колбэка приводило к повторному вызову
        того же колбэка с этим исключением, из-за чего после неудачной
        печати форма очищалась и показывалась ошибка о несохранении.
        """
        handled = 0
        while True:
            try:
                item = self._done.get_nowait()
            except queue.Empty:
                break
            handled += 1
            try:
                if item.error is not None:
                    self._report(item.task, item.error)
                else:
                    item.task.on_success(item.result)
            except Exception:
                log.exception("Ошибка в обработчике задачи %s", item.task.name)
            finally:
                if item.task.on_finally is not None:
                    try:
                        item.task.on_finally()
                    except Exception:
                        log.exception("Ошибка в on_finally задачи %s", item.task.name)
                with self._lock:
                    self._running -= 1
        return handled

    @staticmethod
    def _report(task: Task, error: Exception) -> None:
        if task.on_error is not None:
            task.on_error(error)
        else:
            log.error("Задача %s упала: %s", task.name, error)

    def shutdown(self) -> None:
        self._todo.put(None)

    # --- рабочий поток -----------------------------------------------

    def _loop(self) -> None:
        while True:
            task = self._todo.get()
            if task is None:
                return
            attempt = 0
            while True:
                try:
                    result = task.func()
                except Exception as e:  # noqa: BLE001 — сюда прилетает что угодно
                    if attempt < task.retries:
                        attempt += 1
                        log.warning(
                            "Задача %s упала (%s), повтор %s из %s",
                            task.name, e, attempt, task.retries,
                        )
                        time.sleep(task.retry_delay * attempt)
                        continue
                    log.debug("Задача %s: %s", task.name, traceback.format_exc())
                    self._done.put(_Done(task=task, error=e))
                else:
                    self._done.put(_Done(task=task, result=result))
                break


def attach_to_tk(runner: TaskRunner, widget, interval_ms: int = 50) -> None:
    """Периодический опрос очереди из главного цикла tkinter."""

    def tick():
        runner.poll()
        widget.after(interval_ms, tick)

    widget.after(interval_ms, tick)
