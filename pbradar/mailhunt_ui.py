"""MailHunt workspace embedded in LeadHunt; local-only preview."""
from contextlib import closing
from tkinter import messagebox
import customtkinter as ctk

from .core import connect_db
from .mailhunt import TEMPLATES, init_schema, save_address, record_permission, suppress, save_draft


def open_mailhunt(parent):
    existing = getattr(parent, "_mailhunt_window", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return
    win = ctk.CTkToplevel(parent)
    parent._mailhunt_window = win
    win.title("LeadHunt · MailHunt")
    win.geometry("920x800")
    win.minsize(700, 650)
    if getattr(parent, "window_icon", None):
        win.after(300, lambda: win.winfo_exists() and win.iconphoto(False, parent.window_icon))
    panel = ctk.CTkScrollableFrame(win)
    panel.pack(fill="both", expand=True, padx=18, pady=18)
    ctk.CTkLabel(panel, text="MailHunt", font=("Segoe UI", 26, "bold")).pack(anchor="w")
    ctk.CTkLabel(panel, text="Локальні чернетки · Відправлення вимкнено", text_color="#f4bc65").pack(anchor="w")

    def entry(label):
        ctk.CTkLabel(panel, text=label).pack(anchor="w", pady=(8, 2))
        e = ctk.CTkEntry(panel)
        e.pack(fill="x")
        return e

    email = entry("Email одержувача")
    company = entry("Компанія")
    source = entry("Джерело контакту (URL або запис CRM)")
    evidence = entry("Підтвердження дозволу (дата, запит або запис CRM)")
    choices = {"Не підтверджено": "", "Запит на матеріали": "requested_reply", "Згода на маркетинг": "marketing_opt_in"}
    permission = ctk.CTkOptionMenu(panel, values=list(choices))
    permission.pack(anchor="w", pady=8)
    subject = entry("Тема")
    ctk.CTkLabel(panel, text="Текст листа").pack(anchor="w")
    body = ctk.CTkTextbox(panel, height=180)
    body.pack(fill="x")

    def apply_template(name):
        title, text = TEMPLATES[name]
        subject.delete(0, "end")
        subject.insert(0, title)
        body.delete("1.0", "end")
        body.insert("1.0", text)

    ctk.CTkOptionMenu(panel, values=list(TEMPLATES), command=apply_template).pack(anchor="w", pady=8)
    history = ctk.CTkTextbox(panel, height=125)

    def refresh():
        with closing(connect_db()) as con:
            init_schema(con)
            rows = con.execute("SELECT email,subject,created_at FROM mh_drafts ORDER BY id DESC LIMIT 50").fetchall()
        history.configure(state="normal")
        history.delete("1.0", "end")
        history.insert("1.0", "\n".join(f"{r[2]} | {r[0]} | {r[1]}" for r in rows) or "Чернеток ще немає")
        history.configure(state="disabled")

    def action(kind):
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    address = save_address(con, email.get(), company.get(), source.get())
                    if kind == "permission":
                        record_permission(con, address, choices[permission.get()], evidence.get())
                    elif kind == "suppress":
                        suppress(con, address, evidence.get())
                    elif kind == "draft":
                        save_draft(con, address, subject.get(), body.get("1.0", "end-1c"))
            refresh()
            messagebox.showinfo("MailHunt", "Збережено локально. Лист не відправлено.", parent=win)
        except Exception as exc:
            messagebox.showerror("MailHunt", str(exc), parent=win)

    buttons = ctk.CTkFrame(panel, fg_color="transparent")
    buttons.pack(fill="x", pady=6)
    for title, kind in [("Зберегти контакт", "contact"), ("Записати дозвіл", "permission"),
                        ("Зберегти чернетку", "draft"), ("Стоп-лист", "suppress")]:
        ctk.CTkButton(buttons, text=title, width=130, command=lambda k=kind: action(k)).pack(side="left", padx=3)
    ctk.CTkLabel(panel, text="Останні чернетки").pack(anchor="w", pady=(10, 2))
    history.pack(fill="x")
    refresh()
