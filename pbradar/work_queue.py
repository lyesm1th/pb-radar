"""Dedicated workspace for contacts selected with the checkmark in LeadHunt."""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import re
import sys
import queue
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

import customtkinter as ctk

from .core import (CONTACT_STATUSES, connect_db, read_contacts, read_setting,
                   read_work_contacts, save_work_result, set_work_completed, set_work_selected,
                   sort_work_contacts, visible_link, write_setting)
from .bitrix_sync import (Bitrix, SyncError, apply, explicit_fields, fingerprint, invalid,
                          lookup_phone, proposal, seal, target_manager, unseal,
                          choose_lead, editable_leads, draft_fields, lead_stages, default_lead_title)
from .sources import SOURCE_STYLES, source_label
from .branding import apply_window_icon

BG = "#090f1c"
PANEL = "#121d30"
PANEL_RAISED = "#182740"
TEXT = "#eaf0fa"
MUTED = "#8da0ba"
ACCENT = "#dc2934"
FONT = "Segoe UI"


class WorkQueueWindow(ctk.CTkToplevel):
    """Contacts in work; phone is the stable identifier, not a row index."""

    def __init__(self, master, *, on_change):
        super().__init__(master)
        apply_window_icon(self)
        self.title("LeadHunt · Контакти в роботі")
        self.geometry("1300x820")
        self.minsize(970, 610)
        self.configure(fg_color=BG)
        self.on_change = on_change
        self.active_phone: str | None = None
        self.rows: dict[str, dict] = {}
        self.dirty = False
        self._loading = False
        self._selection_lock = False
        self.sort_key = "last_contact_date"
        self.sort_descending = True
        self.date_picker = None
        self._sync_busy = False
        self._crm_results = {}
        self._crm_busy = False
        self._crm_generation = 0
        self._crm_pending = set()
        self._crm_inflight = set()
        self._crm_config_key = None
        self._crm_stop = threading.Event()
        self._manager_labels = {}
        self._manager_portal = ""
        self._manager_default = "Мій профіль"
        self.completed_view = False
        self._lead_choices = {}
        self._lead_snapshot = {}
        self._crm_edited = False
        self._selected_lead = ""
        self._selected_portal = ""
        self._stage_labels = {}
        self._stage_options = {}
        self._snapshot_stage = ""

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=20, pady=(16, 9))
        ctk.CTkLabel(top, text="КОНТАКТИ В РОБОТІ", text_color=TEXT,
                     font=(FONT, 19, "bold")).pack(side="left")
        self.counter = tk.StringVar(value="")
        ctk.CTkLabel(top, textvariable=self.counter, text_color=MUTED,
                     font=(FONT, 12)).pack(side="left", padx=18)
        ctk.CTkButton(top, text="↻ Оновити", width=105, fg_color=PANEL_RAISED,
                      command=self.refresh_crm).pack(side="right")

        ctk.CTkButton(top, text="SYNC · Bitrix24", width=140, fg_color=ACCENT,
                      command=self.sync).pack(side="right", padx=(0, 8))
        ctk.CTkButton(top, text="⚙ CRM", width=82, fg_color=PANEL_RAISED,
                      command=self.configure_crm).pack(side="right", padx=(0, 8))
        content = ctk.CTkFrame(self, fg_color="transparent")
        content.pack(fill="both", expand=True, padx=20, pady=(0, 17))
        left = ctk.CTkFrame(content, fg_color=PANEL)
        # Reserve the editor before the wide Treeview claims the remaining space.
        editor = ctk.CTkFrame(content, fg_color=PANEL, width=365)
        editor.pack(side="right", fill="y", expand=False, padx=(9, 0))
        editor.pack_propagate(False)
        footer = ctk.CTkFrame(editor, fg_color=PANEL)
        footer.pack(side="bottom", fill="x")
        right = ctk.CTkScrollableFrame(editor, fg_color=PANEL)
        right.pack(fill="both", expand=True)
        left.pack(side="left", fill="both", expand=True, padx=(0, 9))

        tabs = ctk.CTkFrame(left, fg_color="transparent")
        tabs.pack(fill="x", padx=12, pady=(12, 4))
        self.work_tab = ctk.CTkButton(tabs, text="В роботі · 0", fg_color="#24528a",
                                     command=lambda: self.switch_view(False))
        self.work_tab.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.completed_tab = ctk.CTkButton(tabs, text="Опрацьовано · 0", fg_color=PANEL_RAISED,
                                          command=lambda: self.switch_view(True))
        self.completed_tab.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ctk.CTkButton(left, text="↩ Повернути в загальний список", fg_color=PANEL_RAISED,
                      command=self.return_to_radar).pack(fill="x", padx=12, pady=(4, 6))
        self.archive_hint = tk.StringVar(value="☐ — перенести в «Опрацьовано»")
        ctk.CTkLabel(left, textvariable=self.archive_hint, text_color=MUTED,
                     font=(FONT, 11)).pack(anchor="w", padx=12)
        self.crm_summary = tk.StringVar(value="CRM: не перевірено")
        ctk.CTkLabel(left, textvariable=self.crm_summary, text_color=MUTED,
                     font=(FONT, 11), wraplength=650, justify="left").pack(anchor="w", padx=12, pady=(6, 0))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        ctk.CTkEntry(left, textvariable=self.search_var,
                     placeholder_text="Пошук за компанією, номером, статусом або результатом…",
                     fg_color="#0d1727", border_color="#29445f", height=38
                     ).pack(fill="x", padx=12, pady=12)

        table_box = tk.Frame(left, bg=PANEL, highlightthickness=0)
        table_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        columns = ("completed", "name", "phone", "crm", "crm_owner", "crm_last", "status", "last_contact_date", "next_contact_date", "contact_result", "source")
        style = ttk.Style(self)
        style.configure("PBWork.Treeview", background=PANEL, fieldbackground=PANEL,
                        foreground=TEXT, rowheight=31, font=(FONT, 10))
        style.configure("PBWork.Treeview.Heading", background=PANEL_RAISED,
                        foreground=TEXT, font=(FONT, 10, "bold"))
        style.map("PBWork.Treeview", background=[("selected", "#60303b")],
                  foreground=[("selected", "#ffffff")])
        self.table = ttk.Treeview(table_box, columns=columns, show="headings",
                                  selectmode="browse", style="PBWork.Treeview")
        self.heading_titles = {}
        for key, title, width in (
            ("completed", "Готово", 70), ("name", "Компанія", 195), ("phone", "Телефон", 140),
            ("crm", "Bitrix24", 132), ("crm_owner", "Відповідальний CRM", 190),
            ("crm_last", "Остання комунікація CRM", 185),
            ("status", "Поточний статус", 156),
            ("last_contact_date", "Контакт", 106), ("next_contact_date", "Передзвонити", 120),
            ("contact_result", "Результат контакту", 250),
            ("source", "Джерело", 115),
        ):
            self.heading_titles[key] = title
            self.table.heading(key, text=title)
            if key != "completed":
                self.table.heading(key, command=lambda field=key: self.sort_by(field))
            self.table.column(key, width=width, minwidth=65, stretch=False,
                              anchor="center" if key == "completed" else "w")
        self.update_sort_headings()
        y = ttk.Scrollbar(table_box, orient="vertical", command=self.table.yview)
        x = ttk.Scrollbar(table_box, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        y.pack(side="right", fill="y")
        x.pack(side="bottom", fill="x")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.choose_row)
        self.table.bind("<Button-1>", self.toggle_completed_row)
        self.table.bind("<Double-1>", self.copy_phone_cell)
        self.table.bind("<Control-c>", self.copy_selected_phone)
        self.table.bind("<Control-C>", self.copy_selected_phone)
        self.table.bind("<Button-3>", self.phone_menu)
        self._phone_menu = tk.Menu(self, tearoff=False)
        for state, color, bg in (("new", "#8be6b0", "#16352d"),
                                 ("existing", "#ff9c9c", "#3b2029"),
                                 ("unknown", "#aebbd0", PANEL)):
            self.table.tag_configure("crm:" + state, foreground=color, background=bg)

        ctk.CTkLabel(right, text="КАРТКА КОНТАКТУ", font=(FONT, 15, "bold"),
                     text_color=TEXT).pack(anchor="w", padx=16, pady=(17, 8))
        self.selected_name = tk.StringVar(value="Оберіть контакт зліва")
        ctk.CTkLabel(right, textvariable=self.selected_name, text_color=TEXT,
                     wraplength=330, justify="left", font=(FONT, 12, "bold")
                     ).pack(fill="x", padx=16, pady=(0, 8))
        self.selected_phone = tk.StringVar(value="")
        self.phone_label = ctk.CTkLabel(right, textvariable=self.selected_phone,
                     text_color="#8ac2ff", font=(FONT, 13))
        self.phone_label.pack(anchor="w", padx=16, pady=(0, 3))
        self.crm_detail = tk.StringVar(value="")
        ctk.CTkLabel(right, textvariable=self.crm_detail, text_color=MUTED,
                     wraplength=330, justify="left", font=(FONT, 11)
                     ).pack(fill="x", padx=16, pady=(0, 4))
        self.crm_open = ctk.CTkButton(right, text="Відкрити картку CRM", width=160,
                                      fg_color=PANEL_RAISED, command=self.open_crm, state="disabled")
        self.crm_open.pack(fill="x", padx=16, pady=(0, 6))
        phone_actions = ctk.CTkFrame(footer, fg_color="transparent")
        phone_actions.pack(side="top", fill="x", padx=16, pady=(6, 3))
        self.copy_button = ctk.CTkButton(phone_actions, text="Копіювати номер",
                                         fg_color=PANEL_RAISED, command=self.copy_phone, width=140)
        self.copy_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.dial_button = ctk.CTkButton(phone_actions, text="Зателефонувати",
                                         fg_color="#24528a", command=self.dial_phone, width=140)
        self.dial_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        ctk.CTkButton(footer,text="Email · Зафіксувати згоду",command=self.record_mail_consent,fg_color="#21774c").pack(fill="x",padx=16,pady=4)
        self.phone_label.bind("<Button-1>", lambda _: self.copy_phone())
        ctk.CTkLabel(right, text="Лід CRM за номером", text_color=MUTED,
                     font=(FONT, 11)).pack(anchor="w", padx=16)
        self.lead_var = tk.StringVar(value="Не перевірено")
        self.lead_choice = ttk.Combobox(right, textvariable=self.lead_var, state="readonly")
        self.lead_choice.pack(fill="x", padx=16, pady=(2, 6))
        self.lead_choice.bind("<<ComboboxSelected>>", self.select_crm_lead)
        self.crm_vars = {}
        for key, title, placeholder in (
                ("crm_title", "Назва ліда", "За замовчуванням — назва компанії"),
                ("crm_company", "Компанія", "Як у радарі / CRM"),
                ("crm_first_name", "Ім’я контакту", "Ім’я"),
                ("crm_last_name", "Прізвище контакту", "Прізвище"),
                ("crm_post", "Посада контакту", "Посада")):
            ctk.CTkLabel(right, text=title, text_color=MUTED, font=(FONT, 11)).pack(anchor="w", padx=16)
            var = tk.StringVar()
            self.crm_vars[key] = var
            ctk.CTkEntry(right, textvariable=var, placeholder_text=placeholder,
                         fg_color="#0d1727", border_color="#29445f").pack(fill="x", padx=16, pady=(2, 5))
            var.trace_add("write", lambda *_: self.mark_crm_dirty())
        ctk.CTkLabel(right, text="Стадія ліда в Bitrix24", text_color=MUTED,
                     font=(FONT, 11)).pack(anchor="w", padx=16)
        self.stage_var = tk.StringVar(value="—")
        self.stage_choice = ttk.Combobox(right, textvariable=self.stage_var, state="disabled")
        self.stage_choice.pack(fill="x", padx=16, pady=(2, 6))
        self.stage_choice.bind("<<ComboboxSelected>>", lambda _: self.mark_crm_dirty())
        ctk.CTkLabel(right, text="Відповідальний за лід", text_color=MUTED,
                     font=(FONT, 11)).pack(anchor="w", padx=16)
        self.manager_var = tk.StringVar(value=self._manager_default)
        self.manager_choice = ttk.Combobox(right, textvariable=self.manager_var,
                                          values=[self._manager_default], state="readonly")
        self.manager_choice.pack(fill="x", padx=16, pady=(3, 8))
        self.manager_choice.bind("<<ComboboxSelected>>", lambda _: self.mark_crm_dirty())
        ctk.CTkLabel(right, text="Назва компанії за замовчуванням — із радара.\n"
                     "Порожні поля не стирають дані CRM.", text_color=MUTED,
                     justify="left", font=(FONT, 10)).pack(anchor="w", padx=16, pady=(0, 8))
        ctk.CTkLabel(right, text="Поточний статус", text_color=MUTED,
                     font=(FONT, 11)).pack(anchor="w", padx=16)
        self.status_field = ctk.CTkOptionMenu(
            right, values=list(CONTACT_STATUSES), command=lambda _: self.mark_dirty(with_date=True),
            fg_color="#233a58", button_color="#2d5b81")
        self.status_field.pack(fill="x", padx=16, pady=(4, 11))
        ctk.CTkLabel(right, text="Дата останнього контакту (РРРР-ММ-ДД)",
                     text_color=MUTED, font=(FONT, 10)).pack(anchor="w", padx=16)
        self.date_var = tk.StringVar()
        self.date_var.trace_add("write", lambda *_: self.mark_dirty())
        date_line = ctk.CTkFrame(right, fg_color="transparent")
        date_line.pack(fill="x", padx=16, pady=(4, 12))
        ctk.CTkEntry(date_line, textvariable=self.date_var,
                     placeholder_text="Автоматично після результату",
                     fg_color="#0d1727", border_color="#29445f", width=190
                     ).pack(side="left", fill="x", expand=True)
        ctk.CTkButton(date_line, text="▦", width=39, fg_color=PANEL_RAISED,
                      hover_color="#29445f", command=self.open_calendar
                      ).pack(side="left", padx=(6, 0))
        ctk.CTkButton(date_line, text="Сьогодні", width=64, fg_color=PANEL_RAISED,
                      hover_color="#29445f", command=self.set_today
                      ).pack(side="left", padx=(6, 0))
        ctk.CTkLabel(right, text="Результат розмови / коментар",
                     text_color=MUTED, font=(FONT, 11)).pack(anchor="w", padx=16)
        self.result = ctk.CTkTextbox(right, wrap="word", fg_color="#0d1727",
                                     border_width=1, border_color="#29445f",
                                     font=(FONT, 11), height=115)
        self.result.pack(fill="x", padx=16, pady=(5, 12))
        self.result.bind("<KeyRelease>", lambda _: self.mark_dirty(with_date=True))
        self.plan_var = tk.BooleanVar(value=False)
        self.next_var = tk.StringVar(value="")
        self.invalid_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(right, text="Запланувати контакт", variable=self.plan_var,
                       command=self.toggle_followup).pack(anchor="w", padx=16, pady=(0, 5))
        plan_line = ctk.CTkFrame(right, fg_color="transparent")
        plan_line.pack(fill="x", padx=16, pady=(0, 7))
        ctk.CTkLabel(plan_line, textvariable=self.next_var, text_color=TEXT).pack(side="left", expand=True)
        ctk.CTkButton(plan_line, text="▦ Дата", width=84, fg_color=PANEL_RAISED,
                      command=lambda: self.open_calendar(followup=True)).pack(side="right")
        ctk.CTkCheckBox(right, text="Невалідний · не надсилати в CRM", variable=self.invalid_var,
                       command=self.mark_dirty).pack(anchor="w", padx=16, pady=(0, 9))
        self.save_button = ctk.CTkButton(footer, text="Зберегти локально", fg_color=PANEL_RAISED,
                                         command=self.save)
        self.save_button.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkButton(footer, text="Зберегти та SYNC", fg_color="#21774c",
                      command=self.sync_one).pack(fill="x", padx=16, pady=(0, 8))
        self.sync_status = tk.StringVar(value="")
        ctk.CTkLabel(footer, textvariable=self.sync_status, wraplength=300,
                     justify="left", text_color=MUTED).pack(fill="x", padx=16, pady=(0, 5))
        ctk.CTkButton(right, text="Відкрити сайт / джерело",
                      fg_color=PANEL_RAISED, command=self.open_link
                      ).pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkButton(right, text="↩ Повернути до загального списку",
                      fg_color=PANEL_RAISED, command=self.return_to_radar
                      ).pack(fill="x", padx=16, pady=(0, 14))

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def mark_crm_dirty(self):
        if not self._loading and self.active_phone:
            self._crm_edited = True
            self.mark_dirty()

    def mark_dirty(self, *, with_date: bool = False):
        if self._loading or not self.active_phone:
            return
        if with_date and not self.date_var.get().strip():
            # A date is recorded when the manager edits the result/status,
            # not merely when the contact is moved to the work queue.
            self.date_var.set(dt.datetime.now().astimezone().date().isoformat())
        self.dirty = True

    def set_today(self):
        if self.active_phone:
            self.date_var.set(dt.datetime.now().astimezone().date().isoformat())

    def update_sort_headings(self):
        for field, title in self.heading_titles.items():
            marker = (" ↓" if self.sort_descending else " ↑") if field == self.sort_key else ""
            self.table.heading(field, text=title + marker)

    def sort_by(self, field: str):
        if self.dirty and not self._allow_leave():
            return
        if field == self.sort_key:
            self.sort_descending = not self.sort_descending
        else:
            self.sort_key = field
            self.sort_descending = field == "last_contact_date"
        self.update_sort_headings()
        self.refresh()

    def open_calendar(self, followup=False):
        """Small built-in calendar: no paid service or new dependency."""
        if not self.active_phone:
            return
        if self.date_picker and self.date_picker.winfo_exists():
            self.date_picker.lift()
            self.date_picker.focus_force()
            return
        today = dt.datetime.now().astimezone().date()
        variable = self.next_var if followup else self.date_var
        try:
            initial = dt.date.fromisoformat(variable.get().strip())
        except ValueError:
            initial = today
        popup = ctk.CTkToplevel(self)
        apply_window_icon(popup)
        self.date_picker = popup
        popup.title("Дата наступного контакту" if followup else "Дата контакту")
        popup.geometry("320x345")
        popup.minsize(310, 330)
        popup.resizable(False, False)
        popup.configure(fg_color=BG)
        popup.transient(self)
        popup.lift()
        selected_month = [initial.year, initial.month]
        months = ("", "Січень", "Лютий", "Березень", "Квітень", "Травень",
                  "Червень", "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень")
        header = ctk.CTkFrame(popup, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(12, 6))
        caption = ctk.CTkLabel(header, text="", text_color=TEXT, font=(FONT, 14, "bold"))
        caption.pack(side="left", expand=True)
        cells = ctk.CTkFrame(popup, fg_color="transparent")
        cells.pack(fill="both", expand=True, padx=12)
        actions = ctk.CTkFrame(popup, fg_color="transparent")
        actions.pack(fill="x", padx=12, pady=(5, 12))

        def choose(day):
            variable.set(day.isoformat())
            if followup:
                self.plan_var.set(True)
                self.mark_dirty()
            popup.grab_release()
            popup.destroy()
            self.date_picker = None

        def render():
            year, month = selected_month
            caption.configure(text=f"{months[month]} {year}")
            for widget in cells.winfo_children():
                widget.destroy()
            for col, weekday in enumerate(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд")):
                ctk.CTkLabel(cells, text=weekday, text_color=MUTED, width=36,
                             font=(FONT, 11, "bold")).grid(row=0, column=col, padx=1, pady=1)
            for row, week in enumerate(calendar.monthcalendar(year, month), 1):
                for col, day in enumerate(week):
                    if not day:
                        continue
                    value = dt.date(year, month, day)
                    ctk.CTkButton(
                        cells, text=str(day), width=34, height=32,
                        fg_color=ACCENT if value == initial else PANEL_RAISED,
                        hover_color="#29445f",
                        state="disabled" if (value < today if followup else value > today) else "normal",
                        command=lambda selected=value: choose(selected)
                    ).grid(row=row, column=col, padx=1, pady=1)

        def navigate(delta):
            year, month = selected_month
            offset = year * 12 + month - 1 + delta
            new_year, remainder = divmod(offset, 12)
            if new_year < 1900 or new_year > min(9999, today.year + 20 if followup else today.year):
                return
            new_month = remainder + 1
            if not followup and dt.date(new_year, new_month, 1) > today:
                return
            if followup and (new_year, new_month) < (today.year, today.month):
                return
            selected_month[:] = [new_year, new_month]
            render()

        ctk.CTkButton(header, text="‹", width=36, fg_color=PANEL_RAISED,
                      command=lambda: navigate(-1)).pack(side="left")
        ctk.CTkButton(header, text="›", width=36, fg_color=PANEL_RAISED,
                      command=lambda: navigate(1)).pack(side="right")
        ctk.CTkButton(actions, text="Сьогодні", fg_color=PANEL_RAISED,
                      command=lambda: choose(today)).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ctk.CTkButton(actions, text="Очистити", fg_color=PANEL_RAISED,
                      command=lambda: choose_empty()).pack(side="right", expand=True, fill="x")

        def choose_empty():
            variable.set("")
            if followup:
                self.plan_var.set(False)
                self.mark_dirty()
            popup.destroy()
            self.date_picker = None

        render()
        popup.grab_set()
        popup.focus_force()

    def _allow_leave(self) -> bool:
        if not self.dirty:
            return True
        choice = messagebox.askyesnocancel(
            "Незбережений результат", "Зберегти зміни до переходу?",
            parent=self)
        if choice is None:
            return False
        if choice:
            return self.save(reload=False)
        self.dirty = False
        return True

    def switch_view(self, completed):
        if self._sync_busy or completed == self.completed_view or not self._allow_leave():
            return
        self.completed_view = completed
        self.active_phone = None
        self.refresh()

    def toggle_completed_row(self, event):
        if self.table.identify_region(event.x, event.y) != "cell" or self.table.identify_column(event.x) != "#1":
            return
        phone = self.table.identify_row(event.y)
        if not phone or phone not in self.rows:
            return "break"
        if self._sync_busy or not self._allow_leave():
            return "break"
        try:
            with connect_db() as con:
                set_work_completed(con, phone, not self.completed_view)
        except ValueError as exc:
            messagebox.showerror("Контакти", str(exc), parent=self)
            return "break"
        if self.active_phone == phone:
            self.active_phone = None
        self.dirty = False
        self.on_change()
        self.refresh()
        return "break"

    def refresh(self):
        if self.dirty:
            return  # Do not overwrite notes being typed by a manager.
        with connect_db() as con:
            workspace = read_work_contacts(con, completed=None)
        done_count = sum(bool(r.get("completed_at")) for r in workspace)
        self.work_tab.configure(text=f"В роботі · {len(workspace) - done_count}",
                                fg_color=PANEL_RAISED if self.completed_view else "#24528a")
        self.completed_tab.configure(text=f"Опрацьовано · {done_count}",
                                     fg_color="#24528a" if self.completed_view else PANEL_RAISED)
        self.archive_hint.set("☑ — повернути у «В роботі»" if self.completed_view
                              else "☐ — перенести в «Опрацьовано»")
        all_rows = [r for r in workspace if bool(r.get("completed_at")) == self.completed_view]
        needle = self.search_var.get().casefold().strip()
        filtered = [
            row for row in all_rows
            if not needle or needle in " ".join(str(row.get(k) or "") for k in
                ("name", "phone", "status", "category", "region", "contact_result",
                 "last_contact_date", "source_label")).casefold()
        ]
        field = "source_label" if self.sort_key == "source" else self.sort_key
        if field in ("crm", "crm_owner", "crm_last"):
            ordered = sorted(filtered, key=lambda r: self.crm_display(r["phone"])[("crm", "crm_owner", "crm_last").index(field)].casefold(),
                             reverse=self.sort_descending)
        else:
            ordered = sort_work_contacts(filtered, field, self.sort_descending)
        self.rows = {row["phone"]: row for row in ordered}
        self.counter.set(f"{'Опрацьовано' if self.completed_view else 'В роботі'}: {len(all_rows)}  ·  Знайдено: {len(self.rows)}")
        previous = self.active_phone
        self._selection_lock = True
        scroll = self.table.yview()
        for child in self.table.get_children():
            self.table.delete(child)
        for row in self.rows.values():
            label = row.get("source_label") or source_label(row.get("source_url") or "")
            self.table.insert("", "end", iid=row["phone"],
                              values=("☑" if row.get("completed_at") else "☐", row["name"], row["phone"], *self.crm_display(row["phone"]),
                                      "⛔ " + row["status"] if invalid(row) else row["status"],
                                      row["last_contact_date"], row.get("next_contact_date", ""),
                                      row["contact_result"][:110], label),
                              tags=("crm:" + self.crm_state(row["phone"]),))
        if previous in self.rows:
            self.table.selection_set(previous)
            self.table.focus(previous)
            self._show(self.rows[previous])
        elif self.rows:
            first = next(iter(self.rows))
            self.table.selection_set(first)
            self.table.focus(first)
            self._show(self.rows[first])
        else:
            self._show(None)
        if scroll: self.table.yview_moveto(scroll[0])
        self._selection_lock = False
        self.schedule_crm([r["phone"] for r in all_rows])

    def choose_row(self, _event=None):
        if self._selection_lock:
            return
        selected = self.table.selection()
        if not selected:
            return
        phone = selected[0]
        if phone == self.active_phone:
            return
        if not self._allow_leave():
            if self.active_phone and self.table.exists(self.active_phone):
                self._selection_lock = True
                self.table.selection_set(self.active_phone)
                self._selection_lock = False
            return
        self._show(self.rows.get(phone))

    def _show(self, row):
        self._loading = True
        self.active_phone = row["phone"] if row else None
        self.sync_status.set("Синхронізовано раніше" if row and row.get("crm_synced") else "")
        self.selected_name.set(row["name"] if row else "Оберіть контакт зліва")
        self.selected_phone.set(row["phone"] if row else "")
        self.copy_button.configure(state="normal" if row else "disabled")
        self.dial_button.configure(state="normal" if row else "disabled")
        self._lead_snapshot = {}
        self._snapshot_stage = ""
        self._crm_edited = False
        self._stage_options = {f"{name} · {code}":code for code,name in self._stage_labels.items()}
        self._selected_lead = str(row.get("crm_selected_lead") or "") if row else ""
        self._selected_portal = str(row.get("crm_selected_portal") or "") if row else ""
        stage = row.get("crm_stage","") if row else ""
        self.stage_var.set(next((label for label,code in self._stage_options.items() if code==stage),stage or "—"))
        self.stage_choice.configure(state="readonly" if row and self._stage_options else "disabled", values=list(self._stage_options))
        self.update_crm_detail()
        for key, var in self.crm_vars.items():
            value = row.get(key, "") if row else ""
            if row and key == "crm_title":
                value = default_lead_title(row.get("name"), value)
            var.set(value)
        target = str(row.get("crm_target_manager") or "") if row else ""
        target_portal = row.get("crm_target_portal", "") if row else ""
        self.show_manager(target, target_portal)
        self.status_field.set(row["status"] if row else CONTACT_STATUSES[0])
        self.date_var.set(row["last_contact_date"] if row else "")
        self.next_var.set(row.get("next_contact_date", "") if row else "")
        self.plan_var.set(bool(self.next_var.get()))
        self.invalid_var.set(bool(row and row.get("crm_invalid")))
        self.result.delete("1.0", "end")
        if row:
            self.result.insert("1.0", row["contact_result"])
        self.dirty = False
        self._loading = False
        self.prefill_crm()

    def prefill_crm(self):
        row = self.rows.get(self.active_phone or "", {})
        result = self._crm_results.get(self.active_phone or "", {})
        portal = self._crm_config_key[0] if self._crm_config_key else ""
        leads = editable_leads(result)
        self._lead_choices = {f"#{m['id']} · {m['title'] or 'Без назви'} · {m['manager']}": m for m in leads}
        self.lead_choice.configure(values=list(self._lead_choices),
                                   state="readonly" if leads else "disabled")
        if not self._selected_lead and self.active_phone:
            stage=self._stage_options.get(self.stage_var.get(),self.stage_var.get())
            self._stage_options={f"{name} · {code}":code for code,name in self._stage_labels.items()}
            self.stage_choice.configure(values=list(self._stage_options),state="readonly" if self._stage_options else "disabled")
            self.stage_var.set(next((label for label,code in self._stage_options.items() if code==stage),stage or "—"))
        if self._crm_edited:
            if not self._selected_lead:
                match=choose_lead(result)
                if match:
                    # Preserve all user-entered values and compare them with the new card.
                    self._selected_lead,self._selected_portal=str(match["id"]),portal
                    self._lead_snapshot=match.get("fields",{}).copy()
                    self._snapshot_stage=match.get("stage","")
                    self.lead_var.set(next((label for label,m in self._lead_choices.items() if m["id"]==match["id"]),""))
                    self._loading=True
                    try:
                        for key,var in self.crm_vars.items():
                            if not var.get().strip(): var.set(self._lead_snapshot.get(key,""))
                    finally: self._loading=False
            return
        if self._selected_lead and self._selected_portal != portal:
            self.lead_var.set("Перевиберіть лід CRM")
            return
        match = choose_lead(result, self._selected_lead)
        if not match:
            self.lead_var.set("Оберіть лід" if leads else "Лідів не знайдено" if result.get("state") in ("new","existing") else "Очікую CRM")
            return
        self.load_crm_lead(match, row)

    def load_crm_lead(self, item, draft=None):
        draft = draft or {}
        portal = self._crm_config_key[0] if self._crm_config_key else ""
        if not portal:
            return
        self._loading = True
        self._selected_lead, self._selected_portal = str(item["id"]), portal
        self._lead_snapshot = item.get("fields", {}).copy()
        self._snapshot_stage = item.get("stage", "")
        self.lead_var.set(next((label for label, m in self._lead_choices.items() if m["id"] == item["id"]), ""))
        for key,var in self.crm_vars.items():
            value = draft.get(key) or self._lead_snapshot.get(key, "")
            if key == "crm_title":
                company = self.rows.get(self.active_phone or "", {}).get("name", "")
                value = default_lead_title(company, draft.get(key), self._lead_snapshot.get(key))
            var.set(value)
        self._stage_options = {f"{name} · {code}":code for code,name in self._stage_labels.items()}
        if self._snapshot_stage and self._snapshot_stage not in self._stage_options.values():
            self._stage_options[self._snapshot_stage] = self._snapshot_stage
        stage = draft.get("crm_stage") or self._snapshot_stage
        self.stage_choice.configure(values=list(self._stage_options),
                state="readonly" if item.get("semantic")=="P" and self._stage_labels else "disabled")
        self.stage_var.set(next((label for label,code in self._stage_options.items() if code==stage), stage or "—"))
        owner = draft.get("crm_target_manager") or item.get("owner", "")
        owner_portal = draft.get("crm_target_portal") or portal
        if owner and owner_portal == portal and owner not in self._manager_labels.values():
            self._manager_labels[f"{owner} · {item.get('manager','ID CRM')}"] = owner
        self._manager_portal = portal
        self.show_manager(owner, owner_portal)
        self._loading = False

    def select_crm_lead(self, _event=None):
        item = self._lead_choices.get(self.lead_var.get())
        if not item:
            return
        if self._crm_edited and not messagebox.askyesno("Картка CRM",
                "Замінити поля CRM даними вибраного ліда? Коментар та локальний статус залишаться.",
                parent=self):
            self.lead_var.set(next((label for label,m in self._lead_choices.items() if str(m["id"])==self._selected_lead), "Оберіть лід"))
            return
        row=self.rows.get(self.active_phone or "", {})
        draft = row if str(row.get("crm_selected_lead") or "") == str(item["id"]) and row.get("crm_selected_portal")==self._crm_config_key[0] else {}
        self.load_crm_lead(item,draft)
        self.mark_crm_dirty()

    def save(self, reload=True):
        if not self.active_phone:
            return False
        try:
            choice = self.manager_var.get()
            target = self._manager_labels.get(choice, "")
            if choice != self._manager_default and not target:
                raise ValueError("Перевиберіть відповідального зі списку CRM.")
            details = draft_fields({key: var.get() for key, var in self.crm_vars.items()}, self._lead_snapshot)
            stage = self._stage_options.get(self.stage_var.get(), "")
            if not stage and self.stage_var.get() not in ("","—"):
                stage = self.rows.get(self.active_phone, {}).get("crm_stage", "")
            details.update(crm_target_manager=target, crm_target_portal=self._manager_portal if target else "",
                           crm_selected_lead=self._selected_lead, crm_selected_portal=self._selected_portal,
                           crm_stage=stage if stage != self._snapshot_stage else "")
            with connect_db() as con:
                save_work_result(con, self.active_phone, self.status_field.get(),
                                 self.result.get("1.0", "end-1c"), self.date_var.get().strip(),
                                 next_contact_date=self.next_var.get() if self.plan_var.get() else "",
                                 crm_invalid=self.invalid_var.get(), crm_details=details)
        except ValueError as exc:
            messagebox.showerror("Не збережено", str(exc), parent=self)
            return False
        self.dirty = False
        self._crm_edited = False
        if reload:
            self.on_change()
            self.refresh()
        else:
            # Switching rows must finish before the main window repaints us.
            self.after_idle(self.on_change)
        return True

    def toggle_followup(self):
        if not self.active_phone:
            self.plan_var.set(False)
            return
        self.mark_dirty()
        if self.plan_var.get():
            if not self.next_var.get():
                self.next_var.set(dt.datetime.now().astimezone().date().isoformat())
            self.open_calendar(followup=True)
        else:
            self.next_var.set("")

    def _background(self, title, fn, done):
        """Modal progress dialog; HTTP and SQLite work never block the Tk thread."""
        if self._sync_busy:
            return
        self._sync_busy = True
        window = ctk.CTkToplevel(self)
        apply_window_icon(window)
        window.title(title)
        window.geometry("410x120")
        window.transient(self)
        window.protocol("WM_DELETE_WINDOW", lambda: None)
        ctk.CTkLabel(window, text=title + "…").pack(pady=17)
        progress = ctk.CTkProgressBar(window, mode="indeterminate")
        progress.pack(fill="x", padx=24, pady=6)
        progress.start()
        window.grab_set()
        messages = queue.Queue()

        def run():
            try:
                messages.put((True, fn()))
            except SyncError as exc:
                messages.put((False, str(exc)))
            except Exception:
                # Never display raw requests exceptions, which may contain secrets.
                messages.put((False, "Неочікувана помилка. Дані CRM перевірте перед повтором."))

        def poll():
            try:
                ok, value = messages.get_nowait()
            except queue.Empty:
                self.after(100, poll)
                return
            progress.stop()
            window.grab_release()
            window.destroy()
            self._sync_busy = False
            if ok:
                done(value)
            else:
                messagebox.showerror("Bitrix24", value, parent=self)

        threading.Thread(target=run, daemon=True).start()
        self.after(100, poll)

    def crm_state(self, phone):
        return self._crm_results.get(phone, {}).get("state", "unknown")

    def crm_display(self, phone):
        result = self._crm_results.get(phone, {})
        state = result.get("state", "unknown")
        if state == "new":
            return "Не знайдено", "—", "—"
        if state == "unknown":
            return ("Недоступно" if result.get("partial") else "Не перевірено"), "—", "—"
        matches = result["matches"]
        owners = list(dict.fromkeys(m["manager"] for m in matches))
        if result.get("mine"):
            owners = ["Мій · " + name for name in owners]
        dates = sorted({m["last"] for m in matches if m["last"]})
        status = f"Є у CRM ({len(matches)})"
        if result.get("partial"):
            status += " *"
        return status, ", ".join(owners), (dates[-1] if len(dates) == 1 else "Кілька дат" if dates else "Немає даних")

    def update_crm_detail(self):
        phone = self.active_phone or ""
        result = self._crm_results.get(phone, {})
        state = self.crm_state(phone)
        status, owners, last = self.crm_display(phone)
        colors = {"new": "#8be6b0", "existing": "#ff9c9c", "unknown": MUTED}
        self.phone_label.configure(text_color=colors[state])
        self.crm_detail.set(f"{status} · {owners}\nКомунікація: {last}" if phone else "")
        self.crm_open.configure(state="normal" if result.get("matches") and self._crm_config_key else "disabled")

    def open_crm(self):
        matches = self._crm_results.get(self.active_phone or "", {}).get("matches", [])
        if not matches or not self._crm_config_key:
            return
        portal = self._crm_config_key[0]
        def open_item(item):
            webbrowser.open(f"https://{portal}/crm/{item['kind'].lower()}/details/{int(item['id'])}/")
        if len(matches) == 1:
            open_item(matches[0])
            return
        window = ctk.CTkToplevel(self)
        apply_window_icon(window)
        window.title("Знайдені картки Bitrix24")
        window.geometry("620x390")
        window.transient(self)
        frame = ctk.CTkScrollableFrame(window)
        frame.pack(fill="both", expand=True, padx=12, pady=12)
        for item in matches:
            ctk.CTkButton(frame,
                          text=f"{item['kind']} #{item['id']} · {item['manager']}\n{item['title']} · {item['last'] or 'дата невідома'}",
                          fg_color=PANEL_RAISED, command=lambda r=item: open_item(r)).pack(fill="x", pady=4)

    def refresh_crm(self):
        self._crm_stop.set()
        self._crm_stop = threading.Event()
        self._crm_generation += 1
        self._crm_results.clear()
        self._crm_pending.clear()
        self._crm_inflight.clear()
        self._crm_busy = False
        if self.dirty:
            # A CRM refresh must never reset an unsaved note.
            for phone in self.rows:
                self.paint_crm(phone)
            self.schedule_crm(list(self.rows))
        else:
            self.refresh()

    def refresh_crm_phone(self, phone):
        if phone not in self.rows or phone in self._crm_inflight: return
        result=self._crm_results.get(phone)
        if result is not None: result["checked"]=0
        self.schedule_crm([phone])

    def paint_crm(self, phone):
        if self.table.exists(phone):
            status, owner, last = self.crm_display(phone)
            for col, value in (("crm", status), ("crm_owner", owner), ("crm_last", last)):
                self.table.set(phone, col, value)
            self.table.item(phone, tags=("crm:" + self.crm_state(phone),))
        if phone == self.active_phone:
            self.update_crm_detail()
            self.prefill_crm()

    def show_manager(self, target, portal):
        label = next((name for name, uid in self._manager_labels.items()
                      if uid == target and portal == self._manager_portal), "")
        values = [self._manager_default, *self._manager_labels]
        if target and not label:
            label = f"ID {target} · перевиберіть"
            values.append(label)
        self.manager_choice.configure(values=values)
        self.manager_var.set(label or self._manager_default)

    def load_manager_choices(self, portal, manager, people):
        # Refresh labels without replacing an unsaved explicit selection.
        selected = self.manager_var.get()
        row = self.rows.get(self.active_phone or "", {})
        target = self._manager_labels.get(selected, str(row.get("crm_target_manager") or ""))
        target_portal = self._manager_portal if selected in self._manager_labels else row.get("crm_target_portal", "")
        if selected == self._manager_default:
            target = ""
        elif selected.startswith("ID ") and not target:
            target = selected.split()[1]
        self._manager_portal = portal
        self._manager_labels = {f"{uid} · {label}": uid for uid, label in people.items()}
        self.show_manager(target, target_portal)

    def schedule_crm(self, phones):
        with connect_db() as con:
            encrypted = read_setting(con, "bitrix_webhook_dpapi")
            raw = read_setting(con, "bitrix_account")
        if not encrypted or not raw:
            self._crm_stop.set()
            self._crm_config_key = None
            self._crm_generation += 1
            self._crm_results.clear()
            self._crm_pending.clear()
            self._crm_inflight.clear()
            self._crm_busy = False
            for phone in self.rows:
                self.paint_crm(phone)
            self.crm_summary.set("CRM не підключено · ⚙ CRM. Сірий — номер не перевірено.")
            return
        try:
            config = json.loads(raw)
            key = (config["portal"], str(config["manager"]), str(config["profile"]), encrypted)
            url = unseal(encrypted)
        except (SyncError, ValueError, KeyError, TypeError):
            self._crm_stop.set()
            self._crm_config_key = None
            self._crm_generation += 1
            self._crm_results.clear()
            self._crm_pending.clear()
            self._crm_inflight.clear()
            self._crm_busy = False
            for phone in self.rows:
                self.paint_crm(phone)
            self.crm_summary.set("CRM недоступна · перевірте підключення.")
            return
        if key != self._crm_config_key:
            self._stage_labels = {}
            self._manager_labels = {}
            self._manager_portal = ""
            self._crm_config_key = key
            self._crm_stop.set()
            self._crm_stop = threading.Event()
            self._crm_generation += 1
            self._crm_results.clear()
            self._crm_pending.clear()
            self._crm_inflight.clear()
            self._crm_busy = False
        now = time.monotonic()
        for phone in phones:
            result = self._crm_results.get(phone)
            if phone not in self._crm_inflight and (result is None or now - result.get("checked", 0) > 900):
                self._crm_pending.add(phone)
        if self._crm_busy:
            return
        if not self._crm_pending:
            self.crm_summary.set("CRM: зелений — не знайдено · червоний — є запис · сірий — невідомо")
            return
        batch = sorted(self._crm_pending, key=lambda phone: (phone != self.active_phone, phone))
        self._crm_pending.clear()
        self._crm_inflight.update(batch)
        self._crm_busy = True
        generation = self._crm_generation
        stop = self._crm_stop
        messages = queue.Queue()
        self.crm_summary.set(f"CRM: перевірка {len(batch)} номерів…")

        def run():
            try:
                api = Bitrix(url)
                if api.portal != key[0] or str(api.profile()["ID"]) != key[2]:
                    raise SyncError("Змінилася авторизація")
                cache = {}
                try:
                    employees = {str(p["ID"]): " ".join(str(p.get(k) or "").strip() for k in ("NAME", "LAST_NAME")).strip()
                                 for p in api.rows("user.get", filter={"ACTIVE": True})
                                 if str(p.get("ID", "")).isdigit()}
                    messages.put(("@managers", employees))
                except (SyncError, TypeError, ValueError, KeyError):
                    pass
                try:
                    messages.put(("@stages", lead_stages(api)))
                except (SyncError, TypeError, ValueError, KeyError):
                    pass
                for phone in batch:
                    if stop.is_set():
                        return
                    try:
                        result = lookup_phone(api, phone, key[1], cache)
                    except Exception:
                        result = {"state": "unknown", "partial": True, "matches": []}
                    messages.put((phone, result))
            except Exception:
                for phone in batch:
                    messages.put((phone, {"state": "unknown", "partial": True, "matches": []}))
            finally:
                messages.put((None, None))

        def poll():
            if generation != self._crm_generation or not self.winfo_exists():
                return
            while True:
                try:
                    phone, result = messages.get_nowait()
                except queue.Empty:
                    self.after(150, poll)
                    return
                if phone is None:
                    self._crm_busy = False
                    self.crm_summary.set("CRM: зелений — не знайдено · червоний — є запис · сірий — невідомо")
                    if self._crm_pending:
                        self.schedule_crm([])
                    return
                if phone == "@stages":
                    self._stage_labels = result
                    self.prefill_crm()
                    continue
                if phone == "@managers":
                    self.load_manager_choices(key[0], key[1], result)
                    continue
                self._crm_pending.discard(phone)
                self._crm_inflight.discard(phone)
                result["checked"] = time.monotonic()
                self._crm_results[phone] = result
                self.paint_crm(phone)

        threading.Thread(target=run, daemon=True).start()
        self.after(150, poll)

    def configure_crm(self):
        if self._sync_busy:
            return
        dialog = ctk.CTkToplevel(self)
        apply_window_icon(dialog)
        dialog.title("Підключення Bitrix24")
        dialog.geometry("650x280")
        dialog.resizable(False, False)
        dialog.transient(self)
        ctk.CTkLabel(dialog, text="URL вхідного вебхука Bitrix24",
                     font=(FONT, 16, "bold")).pack(anchor="w", padx=20, pady=(18, 8))
        ctk.CTkLabel(dialog, text="Скопіюйте URL у Bitrix24 та натисніть «Вставити».\n"
                     "Ключ зберігається у захищеному профілі Windows.",
                     justify="left", wraplength=600).pack(anchor="w", padx=20, pady=(0, 10))
        line = ctk.CTkFrame(dialog, fg_color="transparent")
        line.pack(fill="x", padx=20)
        value = tk.StringVar()
        entry = tk.Entry(line, textvariable=value, show="*", font=(FONT, 12),
                         bg="#182740", fg=TEXT, insertbackground=TEXT, relief="flat")
        entry.pack(side="left", fill="x", expand=True, ipady=9)

        def paste(_event=None):
            try:
                copied = dialog.clipboard_get()
            except tk.TclError:
                messagebox.showwarning("Bitrix24", "Буфер обміну не містить тексту.", parent=dialog)
                return "break"
            if isinstance(copied, str):
                value.set(copied.strip())
                entry.icursor("end")
            return "break"

        def select_all(_event=None):
            entry.selection_range(0, "end")
            entry.icursor("end")
            return "break"

        # Windows virtual-key codes work even with a Ukrainian keyboard layout.
        def ctrl_key(event):
            if event.keycode == 86:
                return paste(event)
            if event.keycode == 65:
                return select_all(event)
            return None

        entry.bind("<Control-KeyPress>", ctrl_key)
        entry.bind("<Control-v>", paste)
        entry.bind("<Control-V>", paste)
        entry.bind("<Shift-Insert>", paste)
        entry.bind("<<Paste>>", paste)
        menu = tk.Menu(entry, tearoff=False)
        menu.add_command(label="Вставити", command=paste)
        menu.add_command(label="Виділити все", command=select_all)
        def popup_menu(event):
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
        entry.bind("<Button-3>", popup_menu)
        ctk.CTkButton(line, text="Вставити", width=100, command=paste).pack(side="left", padx=(10, 0))

        actions = ctk.CTkFrame(dialog, fg_color="transparent")
        actions.pack(fill="x", padx=20, pady=18)
        def submit(_event=None):
            url = value.get().strip()
            if not url:
                messagebox.showwarning("Bitrix24", "Вставте URL вебхука.", parent=dialog)
                return
            value.set("")
            dialog.destroy()
            self._connect_crm(url)
        ctk.CTkButton(actions, text="Скасувати", fg_color=PANEL_RAISED,
                      command=dialog.destroy).pack(side="left")
        ctk.CTkButton(actions, text="Підключити", fg_color=ACCENT,
                      command=submit).pack(side="right")
        entry.bind("<Return>", submit)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()
        entry.focus_force()

    def _connect_crm(self, url):
        def check():
            api = Bitrix(url)
            profile = api.profile()
            api.call("crm.lead.fields")
            # User list is optional; a personal webhook works without user scope.
            employees = [profile]
            try:
                employees += list(api.rows("user.get", filter={"ACTIVE": True}))
            except SyncError:
                pass
            people = {str(p["ID"]): p for p in employees if str(p.get("ID", "")).isdigit()}
            return profile, people, seal(url), api.portal

        def choose(value):
            profile, people, encrypted, portal = value
            labels = {}
            for uid, person in people.items():
                labels[f"{uid} · {person.get('NAME', '')} {person.get('LAST_NAME', '')}".strip()] = uid
            initial = next(k for k, v in labels.items() if v == str(profile["ID"]))
            window = ctk.CTkToplevel(self)
            apply_window_icon(window)
            window.title("Хто працює з LeadHunt?")
            window.geometry("530x255")
            window.transient(self)
            ctk.CTkLabel(window, text=f"Портал: {portal}").pack(pady=(14, 5))
            ctk.CTkLabel(window, text="Виберіть свій обліковий запис Bitrix24.").pack(pady=5)
            field = ttk.Combobox(window, values=list(labels), state="readonly", width=55)
            field.set(initial)
            field.pack(padx=18, pady=6)
            ctk.CTkLabel(window, text="Для кожного менеджера краще використовувати власний вебхук.\n"
                         "Адміністративний вебхук не роздавайте співробітникам.",
                         wraplength=480).pack(pady=6)

            def store():
                manager = labels[field.get()]
                with connect_db() as con:
                    write_setting(con, "bitrix_webhook_dpapi", encrypted)
                    write_setting(con, "bitrix_account", json.dumps(
                        {"portal": portal, "manager": manager,
                         "profile": str(profile["ID"]), "label": field.get()},
                        ensure_ascii=False))
                window.destroy()
                self.refresh_crm()
                messagebox.showinfo("Bitrix24", "Підключення збережено. Тест читання успішний.\n"
                                    "Запис перевірятиметься окремо при SYNC.", parent=self)

            ctk.CTkButton(window, text="Зберегти підключення", command=store).pack(pady=12)
            window.grab_set()

        self._background("Перевірка підключення", check, choose)

    def sync_one(self):
        if self._sync_busy or not self.active_phone:
            return
        phone = self.active_phone
        if not self.save(reload=False):
            return
        self.sync(only_phone=phone)

    def sync(self, only_phone=None):
        if self._sync_busy or not self._allow_leave():
            return
        with connect_db() as con:
            encrypted = read_setting(con, "bitrix_webhook_dpapi")
            raw = read_setting(con, "bitrix_account")
            rows = [r for r in read_contacts(con)
                    if r.get("crm_ready") and (only_phone is None or r["phone"] == only_phone)]
        if not encrypted or not raw:
            messagebox.showinfo("Bitrix24", "Спочатку натисніть ⚙ CRM і підключіть свій акаунт.", parent=self)
            return
        try:
            config = json.loads(raw)
            url = unseal(encrypted)
            manager = str(config["manager"])
            portal = config["portal"]
        except (SyncError, ValueError, KeyError, TypeError):
            messagebox.showerror("Bitrix24", "Перевірте налаштування ⚙ CRM.", parent=self)
            return
        try:
            pending = [r for r in rows if r.get("crm_synced") != fingerprint(r, portal, target_manager(r, portal, manager))]
        except SyncError as exc:
            messagebox.showerror("SYNC", str(exc), parent=self)
            return
        if not pending:
            messagebox.showinfo("Bitrix24", "Немає нових збережених результатів для SYNC.", parent=self)
            return
        # Single-contact send checks creation in the same review dialog.
        # Existing own leads can be sent immediately; new or foreign leads require approval.
        if only_phone:
            if invalid(pending[0]):
                self.sync_status.set("Збережено локально · невалідний контакт, CRM без змін")
                return
            allow_create = True
        else:
            # Safe default for a batch: only update existing leads.
            answer = messagebox.askyesnocancel(
                "SYNC · режим", f"Пакетна синхронізація\nЗбережено результатів: {len(pending)}.\n"
                "Створювати лід, якщо номера немає у CRM?\n"
                "Так — дозволити створення. Ні — лише існуючі ліди (рекомендовано).\n"
                "Усі зміни ще потрібно буде підтвердити.", default="no", parent=self)
            if answer is None:
                return
            allow_create = answer

        def preview():
            api = Bitrix(url)
            if api.portal != portal or str(api.profile()["ID"]) != config["profile"]:
                raise SyncError("Змінилася авторизація. Перевірте ⚙ CRM.")
            plans = []
            for row in pending:
                try:
                    target = target_manager(row, portal, manager)
                    if target != manager:
                        people = api.call("user.get", filter={"ID": int(target), "ACTIVE": True})
                        if not any(str(p.get("ID")) == target and p.get("ACTIVE") not in (False, "N") for p in people):
                            raise SyncError("Обраний менеджер неактивний або недоступний.")
                    # Reconcile a single active lead by phone, including a new telephony lead.
                    if not row.get("crm_selected_lead"):
                        match=choose_lead(lookup_phone(api,row["phone"],manager))
                        if match:
                            row=dict(row,crm_selected_lead=str(match["id"]),crm_selected_portal=portal)
                    with connect_db() as con:
                        dialed=bool(read_setting(con,"bitrix_dial_attempt:"+portal+":"+row["phone"]))
                    plan = proposal(api, row, target, allow_create and not dialed)
                    if dialed and plan["action"]=="skip" and "Лід не знайдено" in plan["reason"]:
                        plan={"action":"skip","reason":"Очікуємо лід телефонії. Перевірте номер у CRM; дубль не створюємо."}
                    if plan["action"] == "create":
                        with connect_db() as con:
                            previous = read_setting(con, "bitrix_create_attempt:" + portal + ":" + row["phone"])
                        if previous:
                            plan = {"action": "skip", "reason": "Є попередня спроба створення; перевірте CRM вручну"}
                except SyncError as exc:
                    plan = {"action": "skip", "reason": str(exc)}
                plans.append((row, plan))
            return plans

        def send(selected):
            def commit():
                api = Bitrix(url)
                if api.portal != portal or str(api.profile()["ID"]) != config["profile"]:
                    raise SyncError("Змінилася авторизація. Запис скасовано.")
                results = []
                for row, plan in selected:
                    try:
                        def guard_create():
                            # Record the intent before calling add. A timeout must
                            # never trigger an automatic second add on this PC.
                            key = "bitrix_create_attempt:" + portal + ":" + row["phone"]
                            with connect_db() as con:
                                if read_setting(con,"bitrix_dial_attempt:"+portal+":"+row["phone"]):
                                    raise SyncError("Очікуємо лід телефонії; створення дубля заблоковано.")
                                if read_setting(con, key):
                                    raise SyncError("Попередня спроба створення; перевірте CRM.")
                                write_setting(con, key, "1")

                        target = target_manager(row, portal, manager)
                        lead_id = apply(api, row, target, plan, allow_create, guard_create)
                        with connect_db() as con:
                            clean = dict(row,crm_selected_lead=str(lead_id),crm_selected_portal=portal)
                            for field in ("crm_title","crm_company","crm_first_name","crm_last_name","crm_post","crm_stage"):
                                clean[field] = ""
                            con.execute("""UPDATE work_items SET crm_synced=?,crm_lead_id=?,crm_selected_lead=?,crm_selected_portal=?,
                                        crm_title='',crm_company='',crm_first_name='',crm_last_name='',crm_post='',crm_stage=''
                                        WHERE phone=?""",
                                        (fingerprint(clean, portal, target), lead_id, str(lead_id), portal, row["phone"]))
                        results.append((True, f"{row['name']}: лід #{lead_id}"))
                    except SyncError as exc:
                        results.append((False, f"{row['name']}: {exc}"))
                    except Exception:
                        results.append((False, f"{row['name']}: непідтверджений результат; перевірте CRM"))
                return results

            def finished(results):
                self.on_change()
                for row,_ in selected:
                    self.refresh_crm_phone(row["phone"])
                done = sum(ok for ok, _ in results)
                if only_phone:
                    self.sync_status.set(("✓ " if done else "Помилка: ") + results[0][1])
                    if done:
                        return
                dialog = ctk.CTkToplevel(self)
                apply_window_icon(dialog)
                dialog.title("Результат SYNC")
                dialog.geometry("680x420")
                dialog.transient(self)
                ctk.CTkLabel(dialog, text=f"Підтверджено: {done} · помилки: {len(results)-done}").pack(pady=10)
                log = ctk.CTkTextbox(dialog, wrap="word")
                log.pack(fill="both", expand=True, padx=14, pady=8)
                log.insert("end", "\n".join(("✓ " if ok else "! ") + line for ok, line in results))
                log.configure(state="disabled")
                ctk.CTkButton(dialog, text="Закрити", command=dialog.destroy).pack(pady=10)
                dialog.grab_set()

            self._background("Синхронізація CRM", commit, finished)

        def review(plans):
            if only_phone and len(plans) == 1:
                row, plan = plans[0]
                if (plan["action"] == "update" and plan["owner"] == manager
                        and target_manager(row, portal, manager) == manager and not plan.get("conflicts")
                        and not row.get("crm_stage")):
                    send(plans)
                    return
                if plan["action"] == "skip":
                    self.sync_status.set("CRM без змін: " + plan["reason"])
                    messagebox.showinfo("SYNC", plan["reason"], parent=self)
                    return
            window = ctk.CTkToplevel(self)
            apply_window_icon(window)
            window.title("SYNC · Перевірка перед записом")
            window.geometry("820x520")
            window.minsize(540, 360)
            window.transient(self)
            # Reserve footer space before the expanding report and transfer list.
            buttons = ctk.CTkFrame(window, fg_color="transparent")
            buttons.pack(side="bottom", fill="x", padx=16, pady=(8, 12))
            body = ctk.CTkFrame(window, fg_color="transparent")
            body.pack(fill="both", expand=True)
            body.grid_columnconfigure(0, weight=1)
            body.grid_rowconfigure(1, weight=1)
            ready = [(row, plan) for row, plan in plans if plan["action"] != "skip"]
            # Never transfer another manager's lead on a blanket batch confirmation.
            # Each such transfer requires its own explicit selection.
            transfer_vars = {}
            transfers = [(row, plan) for row, plan in ready
                         if plan["action"] == "update" and
                         (plan["owner"] != manager or plan["owner"] != target_manager(row, portal, manager))]
            ctk.CTkLabel(body, text=f"{config['label']} · до запису: {len(ready)} · пропусків: {len(plans)-len(ready)}").grid(row=0, column=0, sticky="ew", pady=10)
            report = ctk.CTkTextbox(body, wrap="word", height=90)
            report.grid(row=1, column=0, sticky="nsew", padx=16, pady=(0, 8))
            for row, plan in plans:
                report.insert("end", f"{row['name']} · {row['phone']}\n"
                              f"{plan['reason']}\n"
                              f"Відповідальний: ID {target_manager(row, portal, manager) if plan['action'] != 'skip' else '—'}\n"
                              f"Поля: {', '.join(f'{k}={v}' for k, v in explicit_fields(row).items()) or 'без додаткових змін'}\n"
                              f"{'Заміна заповнених полів: ' + ', '.join(plan['conflicts']) + chr(10) if plan.get('conflicts') else ''}"
                              f"Статус: {row['status']} · наступний контакт: {row.get('next_contact_date') or 'не заплановано'}"
                              f"{' (18:00, місцевий час ПК)' if row.get('next_contact_date') else ''}\n"
                              f"Коментар: {row.get('contact_result') or '—'}\n\n")
            report.configure(state="disabled")
            if transfers:
                ctk.CTkLabel(body, text="Позначте ліди, передачу яких підтверджуєте:").grid(row=2, column=0, sticky="w", padx=16)
                choices = (ctk.CTkFrame(body) if len(transfers) == 1
                           else ctk.CTkScrollableFrame(body, height=min(100, 30 * len(transfers))))
                choices.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 4))
                for row, plan in transfers:
                    flag = tk.BooleanVar(value=False)
                    transfer_vars[row["phone"]] = flag
                    ctk.CTkCheckBox(choices, variable=flag,
                                    text=f"{row['name']} · #{plan['id']} · {plan['owner']} → {target_manager(row, portal, manager)}").pack(anchor="w", pady=3)

            def write():
                selected = [(row, plan) for row, plan in ready
                            if row["phone"] not in transfer_vars or transfer_vars[row["phone"]].get()]
                if not selected:
                    messagebox.showinfo("SYNC", "Немає підтверджених записів.", parent=window)
                    return
                window.destroy()
                send(selected)

            ctk.CTkButton(buttons, text="Скасувати", command=window.destroy).pack(side="left")
            confirm = ctk.CTkButton(buttons, text="Підтвердити запис", fg_color="#24834e", command=write,
                                    width=190, state="disabled")
            confirm.pack(side="right")

            def update_confirm(*_):
                count = sum(row["phone"] not in transfer_vars or transfer_vars[row["phone"]].get()
                            for row, _plan in ready)
                confirm.configure(text=f"Підтвердити запис ({count})",
                                  state="normal" if count else "disabled")

            for flag in transfer_vars.values():
                flag.trace_add("write", update_confirm)
            update_confirm()
            window.bind("<Escape>", lambda _event: window.destroy())
            window.grab_set()

        self._background("Перевірка лідів у CRM", preview, review)

    def copy_phone(self, phone=None):
        phone = phone or self.active_phone
        if phone and phone in self.rows:
            self.clipboard_clear()
            self.clipboard_append(phone)
            self.update_idletasks()
            self.sync_status.set(f"Скопійовано: {phone}")

    def copy_phone_cell(self, event):
        if self.table.identify_region(event.x, event.y) == "cell" and self.table.identify_column(event.x) == "#3":
            self.copy_phone(self.table.identify_row(event.y))
            return "break"

    def copy_selected_phone(self, _event=None):
        selected = self.table.selection()
        if selected:
            self.copy_phone(selected[0])
        return "break"

    def phone_menu(self, event):
        phone = self.table.identify_row(event.y)
        if not phone or phone not in self.rows:
            return
        self._phone_menu.delete(0, "end")
        self._phone_menu.add_command(label=f"Копіювати {phone}", command=lambda: self.copy_phone(phone))
        self._phone_menu.add_command(label="Зателефонувати", command=lambda: self.dial_phone(phone))
        try:
            self._phone_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._phone_menu.grab_release()
        return "break"

    def dial_phone(self, phone=None):
        phone = phone or self.active_phone
        if not phone or phone not in self.rows or not re.fullmatch(r"\+380\d{9}", phone):
            return
        if invalid(self.rows[phone]) or (phone == self.active_phone and self.invalid_var.get()):
            messagebox.showinfo("Дзвінок", "Контакт позначено як невалідний або не контактувати.", parent=self)
            return
        if not messagebox.askyesno("Зателефонувати", f"Передати {phone} у застосунок телефонії Windows?\n"
                                   "Використовується налаштований обробник tel:.", parent=self):
            return
        try:
            if sys.platform != "win32":
                raise OSError("Windows required")
            os.startfile("tel:" + phone)
            if self._crm_config_key:
                with connect_db() as con:
                    write_setting(con,"bitrix_dial_attempt:"+self._crm_config_key[0]+":"+phone,"1")
            for delay in (3000,12000,30000,60000):
                self.after(delay,lambda p=phone:self.refresh_crm_phone(p))
            self.sync_status.set("Номер передано у телефонію Windows; дзвінок не підтверджено.")
        except OSError:
            self.copy_phone(phone)
            messagebox.showinfo("Телефонія", "Не знайдено обробник tel: або він недоступний. Номер скопійовано. "
                                "Налаштуйте застосунок телефонії за замовчуванням у Windows.", parent=self)

    def record_mail_consent(self):
        row=self.rows.get(self.active_phone or "")
        if not row: return
        from .local_crm_email import local_email_index,emails_for
        from .mailhunt_consent_ui import open_consent
        with connect_db() as con:
            emails=emails_for(row,local_email_index(con))
        open_consent(self,row.get("name",""),row.get("website") or row.get("source_url") or "",emails,method="phone")

    def open_link(self):
        row = self.rows.get(self.active_phone or "")
        url = visible_link(row) if row else ""
        if url:
            webbrowser.open(url)

    def return_to_radar(self):
        if self._sync_busy or not self.active_phone or not self._allow_leave():
            return
        phone = self.active_phone
        with connect_db() as con:
            set_work_selected(con, phone, False)
        self.dirty = False
        self.active_phone = None
        self.on_change()
        self.refresh()

    def close(self):
        if self._allow_leave():
            self._crm_stop.set()
            self._crm_generation += 1
            self.destroy()
