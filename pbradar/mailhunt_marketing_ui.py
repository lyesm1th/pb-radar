"""Export approved campaign content to Brevo without uploading recipients."""
from contextlib import closing
import queue
import threading
from tkinter import messagebox
from . import mailhunt_theme as ctk

from .core import connect_db,read_setting
from .mailhunt import init_schema
from .mailhunt_campaigns import init_campaigns,get_campaign
from .mailhunt_secrets import SETTING,unseal_key
from .mailhunt_brevo import BrevoClient
from .mailhunt_activation import init_activation, approved_addresses, schedule_campaign, cancel_campaign
from .mailhunt_testlog import init_testlog
from .mailhunt_provider_lists import init_lists, stage_list, verify_staged_list
from .mailhunt_marketing import (marketing_payload,init_exports,reserve_export,finish_export,create_remote_draft,campaign_report)


def build_marketing_export(win,panel,selected_campaign,stats_panel=None,selected_stats_campaign=None):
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
            cid = (selected_stats_campaign or selected_campaign)()
            with closing(connect_db()) as con:
                init_exports(con)
                init_activation(con)
                row = con.execute("SELECT remote_id FROM mh_activations WHERE campaign_id=? AND status IN ('accepted','cancelled','cancel_unknown')",(cid,)).fetchone()
                if not row:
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
    report_button = ctk.CTkButton(stats_panel if stats_panel is not None else frame,text="Статистика кампанії Brevo",command=report)
    report_button.pack(anchor="w",padx=12,pady=5)

    button = ctk.CTkButton(frame,text="Створити чернетку у Brevo",command=export)
    button.pack(anchor="w",padx=12,pady=5)
    ctk.CTkButton(stats_panel if stats_panel is not None else frame,text="Історія експорту",command=history).pack(anchor="w",padx=12,pady=5)

    list_entry=ctk.CTkEntry(frame,placeholder_text="ID окремого підтвердженого списку Brevo")
    list_entry.pack(fill="x",padx=12,pady=5)
    ctk.CTkLabel(frame,text="Планування лише після доставленого тесту. Список Brevo має точно збігатися з аудиторією і не змінюватися після запуску.",wraplength=700).pack(anchor="w",padx=12)
    activation_results=queue.Queue()

    def activate():
        try:
            cid=selected_campaign()
            list_id=int(list_entry.get())
            from_addr,reply_addr,org=sender.get(),reply.get(),organization.get()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                item=get_campaign(con,cid)
                audience=approved_addresses(con,cid)
                encrypted=read_setting(con,SETTING,"")
            if not encrypted:
                raise ValueError("Спочатку підключіть Brevo")
            if not item["scheduled_utc"]:
                raise ValueError("Спочатку збережіть час кампанії")
            if not audience:
                raise ValueError("Немає підтвердженої аудиторії")
            marketing_payload(item,from_addr,reply_addr,org)
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        if not messagebox.askyesno("MailHunt",
            f"Запланувати реальне відправлення {len(audience)} одержувачам зі списку Brevo #{list_id}?\n"
            f"Кампанія: {item['name']}\nТема: {item['subject']}\nЧас UTC: {item['scheduled_utc']}\n"
            "Підтвердіть згоду всіх адресатів, дозвіл на використання даних у Brevo, правильність відправника і те, що список не змінюватиметься. Brevo виконуватиме розклад.",
            parent=win):
            return
        activation_btn.configure(state="disabled")

        def work():
            try:
                with closing(BrevoClient(unseal_key(encrypted))) as api, closing(connect_db()) as con:
                    init_schema(con)
                    init_campaigns(con)
                    init_testlog(con)
                    init_activation(con)
                    remote=schedule_campaign(con,cid,api,list_id,from_addr,reply_addr,org,item,audience)
                activation_results.put(("ok",f"Brevo прийняв кампанію #{remote}. Перевірте статус розкладу у Brevo."))
            except Exception as exc:
                activation_results.put(("error",str(exc)))

        def poll():
            try:
                kind,msg=activation_results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            activation_btn.configure(state="normal")
            status.configure(text=msg)
            if kind=="ok":
                messagebox.showinfo("MailHunt",msg,parent=win)
            else:
                messagebox.showerror("MailHunt",msg,parent=win)

        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    activation_btn=ctk.CTkButton(frame,text="Запланувати погоджену кампанію в Brevo",command=activate)
    activation_btn.pack(anchor="w",padx=12,pady=5)

    folder=ctk.CTkEntry(frame,placeholder_text="ID погодженої папки Brevo для списків")
    folder.pack(fill="x",padx=12,pady=5)
    list_results=queue.Queue()

    def list_task(verify=False):
        try:
            cid=selected_campaign()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                audience=approved_addresses(con,cid)
                encrypted=read_setting(con,SETTING,"")
            if not encrypted:
                raise ValueError("Спочатку підключіть Brevo")
            folder_id=int(folder.get()) if not verify else None
            if not audience:
                raise ValueError("Немає підтверджених адрес")
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        if not verify and not messagebox.askyesno("MailHunt",
            f"Передати {len(audience)} погоджених email у новий окремий список Brevo? Підтвердіть право компанії на передачу даних. Імпорт не запускає розсилку.",
            parent=win):
            return
        for btn in (stage_btn,verify_btn,activation_btn):
            btn.configure(state="disabled")

        def work():
            try:
                with closing(BrevoClient(unseal_key(encrypted))) as api, closing(connect_db()) as con:
                    init_schema(con)
                    init_campaigns(con)
                    init_lists(con)
                    if verify:
                        lid=verify_staged_list(con,api,cid)
                        msg=f"Список #{lid} перевірено. Можна планувати після інших перевірок."
                    else:
                        lid,pid=stage_list(con,api,cid,folder_id,audience)
                        msg=f"Імпорт прийнято: список #{lid}, процес #{pid}. Перевірте готовність."
                list_results.put(("ok",lid,msg))
            except Exception as exc:
                list_results.put(("error",None,str(exc)))

        def poll():
            try:
                kind,lid,msg=list_results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            for btn in (stage_btn,verify_btn,activation_btn):
                btn.configure(state="normal")
            if kind=="ok":
                list_entry.delete(0,"end")
                list_entry.insert(0,str(lid))
                messagebox.showinfo("MailHunt",msg,parent=win)
            else:
                messagebox.showerror("MailHunt",msg,parent=win)

        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    stage_btn=ctk.CTkButton(frame,text="Створити погоджений список у Brevo",command=list_task)
    stage_btn.pack(anchor="w",padx=12,pady=5)
    verify_btn=ctk.CTkButton(frame,text="Перевірити готовність списку",command=lambda:list_task(True))
    verify_btn.pack(anchor="w",padx=12,pady=5)

    cancel_results=queue.Queue()

    def cancel_remote():
        try:
            cid=selected_campaign()
            with closing(connect_db()) as con:
                init_activation(con)
                row=con.execute("SELECT remote_id,status FROM mh_activations WHERE campaign_id=?",(cid,)).fetchone()
                encrypted=read_setting(con,SETTING,"")
            if not row or not row[0] or not encrypted or row[1] not in ("accepted","cancel_unknown"):
                raise ValueError("Немає кампанії, яку можна скасувати")
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        if not messagebox.askyesno("MailHunt",f"Скасувати кампанію Brevo #{row[0]}? Уже доставлені листи відкликати неможливо.",parent=win):
            return
        cancel_btn.configure(state="disabled")

        def work():
            try:
                with closing(BrevoClient(unseal_key(encrypted))) as api, closing(connect_db()) as con:
                    init_activation(con)
                    remote=cancel_campaign(con,api,cid)
                cancel_results.put(("ok",f"Brevo підтвердив скасування #{remote}. Перевірте звіт."))
            except Exception as exc:
                cancel_results.put(("error",str(exc)))

        def poll():
            try:
                kind,msg=cancel_results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            cancel_btn.configure(state="normal")
            status.configure(text=msg)
            (messagebox.showinfo if kind=="ok" else messagebox.showerror)("MailHunt",msg,parent=win)

        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    cancel_btn=ctk.CTkButton(frame,text="Скасувати кампанію Brevo",command=cancel_remote)
    cancel_btn.pack(anchor="w",padx=12,pady=5)



