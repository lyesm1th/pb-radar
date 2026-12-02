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


def format_duration(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


def stage_status(stage, now, *, stopping=False):
    """Only the allocated budget is known, not the duration of network requests."""
    remaining = max(0, stage["deadline"] - now)
    pending = (stage["total"] - stage["index"]) * stage["budget"]
    if stopping:
        eta = "зупинка після поточного запиту"
    elif remaining <= 0:
        eta = f"завершення поточного запиту · далі до ~{format_duration(pending)} за планом"
    else:
        eta = f"за планом залишилось ~{format_duration(remaining + pending)}"
    return (f"Етап {stage['index']}/{stage['total']} · {stage['source']} · "
            f"завершено {stage['index']-1}/{stage['total']} · {eta}")


def supplement(cancel, progress=None, refresh=None, seconds_per_source=35, on_stage=None):
    """Fair soft time slices; an in-flight HTTP request can outlive its slice."""
    def count():
        with closing(connect_db()) as con:
            return con.execute("SELECT COUNT(DISTINCT phone) FROM contacts").fetchone()[0]
    before = count()
    partial = []
    for index, source in enumerate(SOURCES, 1):
        if cancel.is_set():
            raise InterruptedError()
        if progress:
            progress(f"{source}: швидке доповнення · старі номери не перезаписуються")
        budget = Budget(cancel, seconds_per_source)
        if on_stage:
            on_stage(dict(index=index, total=len(SOURCES), source=source,
                          deadline=budget.deadline, budget=seconds_per_source,
                          new=count()-before, partial=len(partial)))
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
    if on_stage:
        on_stage(dict(index=len(SOURCES), total=len(SOURCES), source="Завершено",
                      finished=True, new=count()-before, partial=len(partial)))
    return (f"Доповнення: +{count()-before} унікальних номерів. Стара база збережена. "
            + ("Частково/недоступно: " + ", ".join(partial) + ". " if partial else "")
            + "Це швидкий прохід; повний збір — окремими кнопками.")
