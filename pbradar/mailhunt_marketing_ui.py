"""Export approved campaign content to Brevo without uploading recipients."""
from contextlib import closing
import queue
import threading
from tkinter import messagebox
import customtkinter as ctk

from .core import connect_db,read_setting
from .mailhunt import init_schema
from .mailhunt_campaigns import init_campaigns,get_campaign
from .mailhunt_secrets import SETTING,unseal_key
from .mailhunt_brevo import BrevoClient
from .mailhunt_marketing import (marketing_payload,init_exports,reserve_export,finish_export,create_remote_draft,campaign_report)


def build_marketing_export(win,panel,selected_campaign):
    frame = ctk.CTkFrame(panel)
    frame.pack(fill="x",pady=12)
    ctk.CTkLabel(frame,text="Brevo · чернетка кампанії",font=("Segoe UI",18,"bold")).pack(anchor="w",padx=12,pady=8)
    ctk.CTkLabel(frame,text="Створює тільки чернетку без адресатів і розкладу. Листи не надсилаються.",
                 wraplength=700).pack(anchor="w",padx=12)
    sender = ctk.CTkEntry(frame,placeholder_text="Підтверджений відправник")
    sender.pack(fill="x",padx=12,pady=5)
    reply = ctk.CTkEntry(frame,placeholder_text="Адреса для відповідей")
    reply.pack(fill="x",padx=12,pady=5)
    organization = ctk.CTkEntry(frame,placeholder_text="Юридична назва та контактні дані")
    organization.pack(fill="x",padx=12,pady=5)
    status = ctk.CTkLabel(frame,text="Чернетка не створена",wraplength=700)
    status.pack(anchor="w",padx=12,pady=6)
    results = queue.Queue()

    def export():
        try:
            cid = selected_campaign()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                item = get_campaign(con,cid)
                encrypted = read_setting(con,SETTING,"")
            if not encrypted:
                raise ValueError("Спочатку перевірте та збережіть ключ Brevo")
            payload = marketing_payload(item,sender.get(),reply.get(),organization.get())
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        if not messagebox.askyesno("MailHunt",f"Створити у Brevo чернетку «{item['name']}» без адресатів і розкладу? Підтвердіть право використовувати відправника.",parent=win):
            return
        button.configure(state="disabled")

        def work():
            try:
                with closing(BrevoClient(unseal_key(encrypted))) as api:
                    api.test_target(payload["sender"]["email"])
                    with closing(connect_db()) as con:
                        init_schema(con)
                        init_campaigns(con)
                        init_exports(con)
                        eid = reserve_export(con,cid,payload,item)
                        try:
                            remote = create_remote_draft(api,payload)
                        except Exception:
                            with con:
                                finish_export(con,eid)
                            raise
                        with con:
                            finish_export(con,eid,remote)
                results.put(("ok",f"Чернетку Brevo #{remote} створено. Не надіслано."))
            except Exception as exc:
                results.put(("error",str(exc)))

        def poll():
            try:
                kind,msg = results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            button.configure(state="normal")
            status.configure(text=msg)
            if kind == "error":
                messagebox.showerror("MailHunt",msg,parent=win)
        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    def history():
        with closing(connect_db()) as con:
            init_exports(con)
            rows = con.execute("SELECT campaign_id,status,remote_id,updated_at FROM mh_marketing_exports ORDER BY id DESC LIMIT 20").fetchall()
        messagebox.showinfo("MailHunt","\n".join(f"План #{r[0]} | {r[1]} | Brevo #{r[2] or '—'} | {r[3]}" for r in rows) or "Історія порожня",parent=win)

    def report():
        try:
            cid = selected_campaign()
            with closing(connect_db()) as con:
                init_exports(con)
                row = con.execute("SELECT remote_id FROM mh_marketing_exports WHERE campaign_id=? AND status='created' ORDER BY id DESC LIMIT 1",(cid,)).fetchone()
                encrypted = read_setting(con,SETTING,"")
            if not row or not encrypted:
                raise ValueError("Потрібні збережений ключ і чернетка Brevo")
            remote_id = row[0]
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        report_button.configure(state="disabled")

        def work():
            try:
                with closing(BrevoClient(unseal_key(encrypted))) as api:
                    data = campaign_report(api,remote_id)
                labels = {"status":"Статус","sent":"Надіслано","delivered":"Доставлено","uniqueViews":"Унікальні відкриття",
                          "uniqueClicks":"Унікальні кліки","hardBounces":"Постійні помилки","softBounces":"Тимчасові помилки",
                          "unsubscriptions":"Відписки","complaints":"Скарги"}
                lines = [f"{labels[k]}: {v if v is not None else 'немає даних'}" for k,v in data.items()]
                reports.put(("ok","\n".join(lines)))
            except Exception:
                reports.put(("error","Звіт Brevo недоступний"))

        def poll():
            try:
                kind,msg = reports.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            report_button.configure(state="normal")
            if kind == "ok":
                messagebox.showinfo("MailHunt",msg,parent=win)
            else:
                messagebox.showerror("MailHunt",msg,parent=win)

        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    reports = queue.Queue()
    report_button = ctk.CTkButton(frame,text="Статистика кампанії Brevo",command=report)
    report_button.pack(anchor="w",padx=12,pady=5)

    button = ctk.CTkButton(frame,text="Створити чернетку у Brevo",command=export)
    button.pack(anchor="w",padx=12,pady=5)
    ctk.CTkButton(frame,text="Історія експорту",command=history).pack(anchor="w",padx=12,pady=5)
