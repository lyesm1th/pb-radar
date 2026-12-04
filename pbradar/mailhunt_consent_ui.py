"""Explicit single-contact confirmation, not a bulk consent override."""
from contextlib import closing
from tkinter import messagebox
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt import init_schema
from .mailhunt_workflow import init_workflow
from .mailhunt_consent import confirm_newsletter

def open_consent(parent,company="",source="",emails=(),on_saved=None):
    win=ctk.CTkToplevel(parent)
    win.title("MailHunt · Згода на новини")
    win.geometry("590x460")
    win.transient(parent)
    win.grab_set()
    ctk.CTkLabel(win,text="Зафіксувати згоду",font=(ctk.FONT,20,"bold")).pack(anchor="w",padx=16,pady=10)
    ctk.CTkLabel(win,text=company or "Новий контакт").pack(anchor="w",padx=16)
    address=ctk.CTkComboBox(win,values=list(emails) or [""])
    address.pack(fill="x",padx=16,pady=8)
    address.set(next(iter(emails),""))
    methods={"Після дзвінка":"phone","Письмова згода / CRM":"written","Моя власна скринька":"own"}
    method=ctk.CTkOptionMenu(win,values=list(methods))
    method.pack(fill="x",padx=16,pady=6)
    evidence=ctk.CTkEntry(win,placeholder_text="Хто погодився / запис CRM / власна скринька")
    evidence.pack(fill="x",padx=16,pady=8)
    confirmed=ctk.CTkCheckBox(win,text="Підтверджую фактичну згоду власника цієї адреси\nна отримання новин POLSKI BRAMY.")
    confirmed.pack(anchor="w",padx=16,pady=8)
    ctk.CTkLabel(win,text="Адреса потрапить у поштову чергу. Лист автоматично не надсилається.",wraplength=540).pack(anchor="w",padx=16,pady=8)
    def save():
        if not confirmed.get():
            messagebox.showinfo("MailHunt","Підтвердьте отриманий дозвіл.",parent=win)
            return
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    init_workflow(con)
                    confirm_newsletter(con,address.get(),company,source,methods[method.get()],evidence.get())
        except ValueError as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        win.destroy()
        if on_saved: on_saved()
    ctk.CTkButton(win,text="Зберегти згоду та додати до черги",command=save).pack(fill="x",padx=16,pady=10)
