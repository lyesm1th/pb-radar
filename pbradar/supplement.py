"""Short, append-only first update. Existing contact and CRM history is authoritative."""
import time
from contextlib import closing
from .core import CATEGORIES, REGIONS, connect_db
from .new_sources import scan_new_sources

SOURCES = ("DECOR.ua", "Rabotniki.ua", "КБУ", "DIM.RIA", "Індустріальні парки", "KyivBuild", "Будмапа")


class Budget:
    def __init__(self, event, seconds):
        self.event = event
        self.deadline = time.monotonic() + seconds

    def is_set(self):
        return self.event.is_set() or time.monotonic() >= self.deadline

    def wait(self, seconds):
        remaining = max(0, self.deadline - time.monotonic())
        self.event.wait(min(seconds, remaining))
        return self.is_set()


def supplement(cancel, progress=None, refresh=None, seconds_per_source=35):
    """Fair soft time slices; an in-flight HTTP request can outlive its slice."""
    def count():
        with closing(connect_db()) as con:
            return con.execute("SELECT COUNT(DISTINCT phone) FROM contacts").fetchone()[0]
    before = count()
    partial = []
    for source in SOURCES:
        if cancel.is_set():
            raise InterruptedError()
        if progress:
            progress(f"{source}: швидке доповнення · старі номери не перезаписуються")
        budget = Budget(cancel, seconds_per_source)
        try:
            r = scan_new_sources(set(CATEGORIES), set(REGIONS), cancel=budget,
                                 progress=progress, refresh=refresh,
                                 source_only=source, append_only=True)
            if r.get("unavailable") or not r.get("candidates"):
                partial.append(source)
        except InterruptedError:
            if cancel.is_set():
                raise
            partial.append(source)
        except Exception:
            partial.append(source)
        if refresh:
            refresh()
    return (f"Доповнення: +{count()-before} унікальних номерів. Стара база збережена. "
            + ("Частково/недоступно: " + ", ".join(partial) + ". " if partial else "")
            + "Це швидкий прохід; повний збір — окремими кнопками.")
