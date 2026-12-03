"""Test-only diagnostic controls for the embedded MailHunt window."""
from contextlib import closing
import queue
import threading
from tkinter import messagebox
from . import mailhunt_theme as ctk

from .core import connect_db, read_setting
from .mailhunt_brevo import BrevoClient, BrevoError
from .mailhunt_secrets import SETTING, unseal_key
from .mailhunt_testlog import init_testlog, reserve_test, finish_test, record_events, resolve_unknown


def build_self_test(parent, panel):
    frame = ctk.CTkFrame(panel)
    frame.pack(fill="x", pady=12)
    ctk.CTkLabel(frame,text="Brevo · тест власної скриньки",font=("Segoe UI",18,"bold")).pack(anchor="w",padx=12,pady=8)
    ctk.CTkLabel(frame,text="Потрібен збережений API-ключ, активний відправник та автентифікований домен. Лише один тест без реклами на email акаунта Brevo.",wraplength=700,justify="left").pack(anchor="w",padx=12)
    sender = ctk.CTkEntry(frame,placeholder_text="Активний email відправника")
    sender.pack(fill="x",padx=12,pady=5)
    recipient = ctk.CTkEntry(frame,placeholder_text="Ваша адреса входу в Brevo")
    recipient.pack(fill="x",padx=12,pady=5)
    status = ctk.CTkLabel(frame,text="Тест ще не виконано",wraplength=700,justify="left")
    status.pack(anchor="w",padx=12)
    results = queue.Queue()
    buttons = []

    def latest():
        with closing(connect_db()) as con:
            init_testlog(con)
            row = con.execute("SELECT operation_id,status,message_id,recipient FROM mh_self_tests ORDER BY rowid DESC LIMIT 1").fetchone()
            events = con.execute("SELECT event,event_date FROM mh_self_test_events WHERE operation_id=? ORDER BY event_date", (row[0],)).fetchall() if row else []
        if row:
            status.configure(text="Останній тест: " + row[1] + "\n" + row[2] + "\n" +
                             "\n".join(f"{e[1]} | {e[0]}" for e in events))
        return row

    def start(task):
        for b in buttons:
            b.configure(state="disabled")

        def worker():
            try:
                results.put(("ok",task()))
            except (BrevoError,ValueError) as exc:
                results.put(("error",str(exc)))
            except Exception:
                results.put(("error","Не вдалося завершити діагностику. Перевірте журнал Brevo."))

        def poll():
            try:
                kind, data = results.get_nowait()
            except queue.Empty:
                parent.after(150,poll)
                return
            for b in buttons:
                b.configure(state="normal")
            latest()
            if kind == "error":
                messagebox.showerror("MailHunt",data,parent=parent)
            else:
                messagebox.showinfo("MailHunt",data,parent=parent)

        threading.Thread(target=worker,daemon=True).start()
        parent.after(150,poll)

    def client():
        with closing(connect_db()) as con:
            encrypted = read_setting(con,SETTING,"")
        if not encrypted:
            raise ValueError("Спочатку перевірте та збережіть API-ключ Brevo.")
        return BrevoClient(unseal_key(encrypted))

    def send():
        s,r = sender.get().strip(),recipient.get().strip()
        if not messagebox.askyesno("MailHunt",f"Надіслати один тестовий лист без реклами з {s} на вашу адресу {r}? Підтвердіть, що маєте право використовувати відправника.",parent=parent):
            return

        def task():
            with closing(client()) as api:
                if api.test_target(s).casefold() != r.casefold():
                    raise ValueError("Тест дозволено лише на email акаунта Brevo.")
                with closing(connect_db()) as con:
                    init_testlog(con)
                    op = reserve_test(con,s,r)
                    try:
                        mid = api.send_self_test(s,r,op)
                    except Exception:
                        with con:
                            finish_test(con,op)
                        raise
                    with con:
                        finish_test(con,op,mid)
                return "Brevo прийняв тест. Доставлення ще не підтверджено."
        start(task)

    def events():
        row = latest()
        if not row or row[1] != "accepted":
            messagebox.showinfo("MailHunt","Немає прийнятого тесту з ідентифікатором.",parent=parent)
            return

        def task():
            with closing(client()) as api:
                found = api.test_events(row[2],row[3])
            with closing(connect_db()) as con:
                init_testlog(con)
                with con:
                    record_events(con,row[0],found)
            return f"Отримано подій: {len(found)}. Перевірте також власну скриньку."
        start(task)

    def review():
        row = latest()
        if not row or row[1] not in ("pending","unknown"):
            return
        if messagebox.askyesno("MailHunt","Ви перевірили журнал Brevo та розумієте, що попередній тест міг бути відправлений? Позначити результат перевіреним без повтору?",parent=parent):
            with closing(connect_db()) as con:
                init_testlog(con)
                with con:
                    resolve_unknown(con,row[0])
            latest()

    for label,command in (("Надіслати тест на свою пошту",send),("Оновити події тесту",events),
                          ("Позначити невідомий результат перевіреним",review)):
        button = ctk.CTkButton(frame,text=label,command=command)
        button.pack(anchor="w",padx=12,pady=5)
        buttons.append(button)
    latest()
