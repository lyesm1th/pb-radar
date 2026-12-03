"""Local configuration for the opt-out-only HTTPS service."""
import base64
import json
import queue
import threading
from contextlib import closing
from tkinter import messagebox
from . import mailhunt_theme as ctk
from .bitrix_sync import _dpapi
from .core import connect_db,read_setting,write_setting
from .mailhunt import init_schema,normalize_email
from .mailhunt_optout import OptoutClient,sync_one

SETTING="mailhunt_optout_dpapi_v1"
PREFIX=b"MailHunt:Optout:v1\x00"


def seal_config(url,key):
    with closing(OptoutClient(url,key)):
        pass
    return base64.b64encode(_dpapi(PREFIX+json.dumps([url,key]).encode())).decode()


def load_config(value):
    raw=_dpapi(base64.b64decode(value,validate=True),True)
    if not raw.startswith(PREFIX): raise ValueError("Невідомий формат")
    url,key=json.loads(raw[len(PREFIX):])
    return url,key


def build_optout(win,panel):
    frame=ctk.CTkFrame(panel,fg_color=ctk.PANEL_RAISED)
    frame.pack(fill="x",pady=12)
    ctk.CTkLabel(frame,text="HTTPS · Відписки",font=(ctk.FONT,18,"bold")).pack(anchor="w",padx=12,pady=8)
    ctk.CTkLabel(frame,text="Сервіс приймає відмови. Автоматичні Gmail-кампанії не активовано.",wraplength=660).pack(anchor="w",padx=12)
    url=ctk.CTkEntry(frame,placeholder_text="HTTPS-адреса сервісу")
    url.pack(fill="x",padx=12,pady=5)
    key=ctk.CTkEntry(frame,placeholder_text="Секрет адміністратора",show="*")
    key.pack(fill="x",padx=12,pady=5)
    address=ctk.CTkEntry(frame,placeholder_text="Email для перевірки")
    address.pack(fill="x",padx=12,pady=5)
    status=ctk.CTkLabel(frame,text="Не налаштовано",wraplength=660)
    status.pack(anchor="w",padx=12,pady=6)
    with closing(connect_db()) as con:
        if read_setting(con,SETTING,""):
            status.configure(text="Захищені налаштування збережено; сервіс ще не перевірено")
    def save():
        try:
            value=seal_config(url.get().strip(),key.get().strip())
            with closing(connect_db()) as con:
                with con:
                    write_setting(con,SETTING,value)
            key.delete(0,"end")
            status.configure(text="Збережено. Перевірте сервіс.")
        except Exception:
            messagebox.showerror("MailHunt","Не вдалося зберегти HTTPS-адресу або захищений ключ.",parent=win)
    results=queue.Queue()
    def check():
        try:
            email=normalize_email(address.get())
        except ValueError:
            messagebox.showinfo("MailHunt","Вкажіть коректну адресу",parent=win)
            return
        check_btn.configure(state="disabled")
        def work():
            try:
                with closing(connect_db()) as con:
                    value=read_setting(con,SETTING,"")
                if not value: raise ValueError()
                with closing(OptoutClient(*load_config(value))) as client:
                    with closing(connect_db()) as con:
                        init_schema(con)
                        with con:
                            blocked=sync_one(con,client,email)
                results.put("Відписка зафіксована у стоп-листі" if blocked else "Відмови не знайдено. Це не означає згоду на розсилку.")
            except Exception:
                results.put("Перевірка не вдалася. Статус невідомий; локальні відмови не змінено.")
        def poll():
            try: msg=results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            check_btn.configure(state="normal")
            status.configure(text=msg)
        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)
    ctk.CTkButton(frame,text="Зберегти налаштування сервісу",command=save).pack(anchor="w",padx=12,pady=6)
    check_btn=ctk.CTkButton(frame,text="Перевірити відписку",command=check)
    check_btn.pack(anchor="w",padx=12,pady=6)
