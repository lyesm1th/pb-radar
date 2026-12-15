"""Read-only Bitrix client directory. Never sends mail or changes CRM."""
from contextlib import closing
import queue
import threading
import webbrowser
from tkinter import ttk,messagebox
from . import mailhunt_theme as ctk
from .core import connect_db,read_setting
from .bitrix_sync import Bitrix,unseal,SyncError
from .mailhunt_crm_clients import init_clients,collect_clients,save_snapshot,read_clients
from .mailhunt import init_schema
from .mailhunt_workflow import init_workflow,import_crm_contacts

LABELS={"lead":"Лід","contact":"Контакт","company":"Компанія"}

def build_crm_clients(win,panel,on_open,on_import=None):
    ctk.CTkLabel(panel,text="Клієнти Bitrix24",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    ctk.CTkLabel(panel,text="Окрема група наявних CRM-записів з email. Комунікація в CRM не є автоматичною згодою на розсилку.",wraplength=750).pack(anchor="w")
    controls=ctk.CTkFrame(panel,fg_color="transparent")
    controls.pack(fill="x",pady=6)
    scope=ctk.CTkOptionMenu(controls,values=["Мої записи","Усі доступні вебхуку"])
    scope.set("Усі доступні вебхуку")
    scope.pack(side="left",padx=4)
    history=ctk.CTkOptionMenu(controls,values=["Є історія листування","Усі з email","Є історія комунікації","Історію не підтверджено"])
    history.pack(side="left",padx=4)
    search=ctk.CTkEntry(panel,placeholder_text="Пошук: компанія, ПІБ, email, телефон, менеджер")
    search.pack(fill="x",pady=6)
    state=ctk.CTkLabel(panel,text="Локальна копія",wraplength=750)
    state.pack(anchor="w",pady=4)
    box=ctk.CTkFrame(panel)
    box.pack(fill="x",pady=8)
    columns=("company","email","kind","owner","last")
    tree=ttk.Treeview(box,style="MailHunt.Treeview",columns=columns,show="headings",height=13,selectmode="browse")
    for key,label,width in zip(columns,("Компанія / контакт","Email","Тип","Менеджер","Останній лист CRM"),(200,220,80,140,155)):
        tree.heading(key,text=label)
        tree.column(key,width=width,minwidth=65)
    ys=ctk.CTkScrollbar(box,orientation="vertical",command=tree.yview)
    xs=ctk.CTkScrollbar(box,orientation="horizontal",command=tree.xview)
    tree.configure(yscrollcommand=ys.set,xscrollcommand=xs.set)
    tree.grid(row=0,column=0,sticky="nsew")
    ys.grid(row=0,column=1,sticky="ns")
    xs.grid(row=1,column=0,sticky="ew")
    box.grid_columnconfigure(0,weight=1)
    detail=ctk.CTkTextbox(panel,height=190)
    detail.pack(fill="x",pady=6)
    detail.configure(state="disabled")
    rows={}
    def selected():
        ids=tree.selection()
        return rows.get(ids[0]) if ids else None
    def show_detail(*_):
        r=selected()
        detail.configure(state="normal")
        detail.delete("1.0","end")
        if r:
            fields=[("Компанія",r["company"]),("Контакт",r["person"]),("Посада",r["post"]),
                    ("Назва картки",r["title"]),("Email",r["email"]),("Телефони",", ".join(r["phones"])),
                    ("Менеджер",r["owner"]),("Стадія",r["stage"]),("Тип / галузь CRM",r["category"]),
                    ("Комунікація",r["last"]),("Джерело історії",r["evidence"]),("Останній вихідний лист",r.get("last_email","")),("Активність листа",r.get("email_activity_id","")),("Історія листів",r.get("email_history_status","Не перевірено")),
                    ("CRM",f'{r["portal"]} | {LABELS[r["kind"]]} #{r["entity_id"]}'),("Оновлено",r["checked_at"])]
            detail.insert("1.0","\n".join(k+": "+(v or "Не вказано") for k,v in fields))
        detail.configure(state="disabled")
    def refresh(*_):
        with closing(connect_db()) as con:
            init_clients(con)
            data=read_clients(con,search.get(),contacted_only=history.get()=="Є історія комунікації")
        if history.get()=="Є історія листування": data=[r for r in data if r.get("email_activity_id")]
        if history.get()=="Історію не підтверджено": data=[r for r in data if not r["last"] and not r.get("email_activity_id")]
        tree.delete(*tree.get_children())
        rows.clear()
        for i,r in enumerate(data):
            key=str(i)
            rows[key]=r
            tree.insert("","end",iid=key,values=(r["company"] or r["person"] or r["title"],r["email"],LABELS[r["kind"]],r["owner"],r.get("last_email") or r.get("email_history_status","Не перевірено")))
        state.configure(text=f'Записів: {len(data)} | Унікальних email: {len({r["email"].casefold() for r in data})}. Дані з локальної копії.')
        show_detail()
    def open_contact():
        r=selected()
        if r: on_open(r)
    def open_crm():
        r=selected()
        if r: webbrowser.open(f'https://{r["portal"]}/crm/{r["kind"]}/details/{r["entity_id"]}/')
    search.bind("<KeyRelease>",refresh)
    history.configure(command=refresh)
    tree.bind("<<TreeviewSelect>>",show_detail)
    results=queue.Queue()
    def sync():
        mine=scope.get()=="Мої записи"
        if not messagebox.askyesno("MailHunt","Зчитати доступні CRM-картки та ознаки історії? Оновимо локальну копію та групу CRM у поштовій базі без надання згоди. CRM не змінюється.",parent=win): return
        button.configure(state="disabled")
        state.configure(text="Зчитування Bitrix24…")
        def work():
            api=None
            try:
                with closing(connect_db()) as con:
                    encrypted=read_setting(con,"bitrix_webhook_dpapi","")
                if not encrypted:
                    results.put(("error","Спочатку налаштуйте вебхук Bitrix24 у LeadHunt"))
                    return
                api=Bitrix(unseal(encrypted))
                manager=str(api.profile()["ID"]) if mine else None
                data=collect_clients(api,mine,progress=lambda msg:results.put(("progress",msg)))
                with closing(connect_db()) as con:
                    init_schema(con)
                    with con:
                        init_clients(con)
                        init_workflow(con)
                        save_snapshot(con,api.portal,data,mine=mine,manager=manager)
                        import_crm_contacts(con,data)
                results.put(("ok",len(data)))
            except (SyncError,ValueError,TypeError,AttributeError):
                results.put(("error","Не вдалося повністю зчитати CRM. Попередню копію збережено. Перевірте права вебхука."))
            except Exception:
                results.put(("error","Помилка імпорту; попередню копію не замінено."))
            finally:
                if api is not None: api.session.close()
        def poll():
            try: kind,msg=results.get_nowait()
            except queue.Empty:
                win.after(200,poll)
                return
            if kind=="progress":
                state.configure(text=msg)
                win.after(200,poll)
                return
            button.configure(state="normal")
            if kind=="ok":
                refresh()
                if on_import: on_import()
            else: state.configure(text=msg)
        threading.Thread(target=work,daemon=True).start()
        win.after(200,poll)
    button=ctk.CTkButton(controls,text="Оновити з Bitrix24",command=sync)
    button.pack(side="left",padx=4)
    ctk.CTkButton(panel,text="Відкрити картку CRM",command=open_crm).pack(anchor="w",pady=4)
    ctk.CTkButton(panel,text="Відкрити контакт у MailHunt",command=open_contact).pack(anchor="w",pady=4)
    refresh()
