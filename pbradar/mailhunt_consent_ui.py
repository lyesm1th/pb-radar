"""One explicit consent checkbox; save immediately when checked."""
from contextlib import closing
from tkinter import messagebox
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt import init_schema
from .mailhunt_workflow import init_workflow
from .mailhunt_consent import confirm_newsletter

def open_consent(parent,company="",source="",emails=(),on_saved=None,method="manual"):
    win=ctk.CTkToplevel(parent)
    win.title("MailHunt · Згода на новини")
    win.geometry("570x245")
    win.transient(parent)
    win.grab_set()
    ctk.CTkLabel(win,text=company or "Новий контакт",font=(ctk.FONT,20,"bold")).pack(anchor="w",padx=16,pady=10)
    address=ctk.CTkComboBox(win,values=list(emails) or [""])
    address.pack(fill="x",padx=16,pady=8)
    address.set(next(iter(emails),""))
    def save():
        if not confirmed.get(): return
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    init_workflow(con)
                    confirm_newsletter(con,address.get(),company,source,method,"Оператор підтвердив фактичну згоду адресата на отримання новин.")
        except (ValueError,OSError) as exc:
            confirmed.deselect()
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        win.destroy()
        if on_saved: on_saved()
    confirmed=ctk.CTkCheckBox(win,text="Отримано згоду на новини (або моя власна скринька)",command=save)
    confirmed.pack(anchor="w",padx=16,pady=10)
    ctk.CTkLabel(win,text="Галочка зберігає дозвіл і додає адресу до черги. Лист не надсилається.",wraplength=530).pack(anchor="w",padx=16,pady=6)
