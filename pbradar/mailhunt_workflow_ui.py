"""Local work queue and explicitly approved, opt-in-only Gmail batches."""
from contextlib import closing
from tkinter import ttk,messagebox
import queue
import threading
from . import mailhunt_theme as ctk
from .core import connect_db,read_setting
from .mailhunt import init_schema,eligible
from .mailhunt_templates import init_templates,templates
from .mailhunt_gmail import SETTING as GMAIL,restore_credentials,init_individual_log
from .mailhunt_optout_ui import SETTING as OPTOUT,load_config
from .mailhunt_optout import OptoutClient,sync_one
from .mailhunt_workflow import init_workflow,add_work,remove_work,work_rows,review_batch
from .mailhunt_batch import send_reviewed_batch

def prepare(con):
    init_schema(con)
    init_individual_log(con)
    with con:
        init_templates(con)
        init_workflow(con)

def build_workflow(win,panel):
    ctk.CTkLabel(panel,text="Поштова черга · У роботі",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    ctk.CTkLabel(panel,text="Виберіть до 30 записів. Лише документована згода на маркетинг дозволяє групове надсилання. Відписки перевіряються перед кожним листом.",wraplength=760).pack(anchor="w")
    mode=ctk.CTkOptionMenu(panel,values=["У роботі","Усі контакти","Клієнти CRM","Інші контакти"])
    mode.pack(anchor="w",pady=5)
    search=ctk.CTkEntry(panel,placeholder_text="Компанія або email")
    search.pack(fill="x",pady=5)
    table=ttk.Treeview(panel,columns=("company","email","crm","status"),show="headings",height=12,selectmode="extended")
    for k,label,w in zip(("company","email","crm","status"),("Компанія","Email","CRM","Статус"),(180,220,100,230)):
        table.heading(k,text=label); table.column(k,width=w)
    table.pack(fill="x",pady=6)
    menu=ctk.CTkOptionMenu(panel,values=["—"])
    menu.pack(fill="x",pady=5)
    state=ctk.CTkLabel(panel,text="",wraplength=760)
    state.pack(anchor="w",pady=5)
    output=ctk.CTkTextbox(panel,height=160)
    output.pack(fill="x",pady=5)
    output.configure(state="disabled")
    records={}; template_ids={}; busy=[False]
    def write(value):
        output.configure(state="normal")
        output.delete("1.0","end"); output.insert("1.0",value); output.configure(state="disabled")
    def refresh(*_):
        with closing(connect_db()) as con:
            prepare(con)
            data=work_rows(con,mode.get()=="У роботі")
            ts=templates(con)
        needle=search.get().strip().casefold()
        choice=mode.get()
        data=[r for r in data if (choice!="Клієнти CRM" or r["crm"]) and (choice!="Інші контакти" or not r["crm"]) and needle in (r["company"]+" "+r["email"]).casefold()]
        old=menu.get()
        template_ids.clear(); template_ids.update({r["name"]:r["id"] for r in ts})
        menu.configure(values=list(template_ids) or ["—"])
        menu.set(old if old in template_ids else next(iter(template_ids),"—"))
        table.delete(*table.get_children()); records.clear()
        for i,r in enumerate(data):
            key=str(i); records[key]=r["email"]
            table.insert("","end",iid=key,values=(r["company"],r["email"],"Є в CRM" if r["crm"] else "Не підтверджено",r["status"]))
        state.configure(text=f"Записів: {len(data)}")
    def selected():
        return [records[i] for i in table.selection() if i in records]
    def modify(remove=False):
        if busy[0]: return
        try:
            with closing(connect_db()) as con:
                prepare(con)
                with con:
                    (remove_work if remove else add_work)(con,selected())
            refresh()
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
    def preview():
        with closing(connect_db()) as con:
            prepare(con)
            return review_batch(con,selected(),template_ids.get(menu.get(),""))
    def describe(r):
        return "Тема: "+r["subject"]+"\n\n"+r["body"]+"\n\n[Персональне HTTPS-посилання відписки додається автоматично]\n\nГотові:\n"+"\n".join(r["ready"])+"\n\nВиключені:\n"+"\n".join(a+" — "+b for a,b in r["excluded"])
    def run(send=False):
        if busy[0]: return
        try:
            if send:
                review=preview()
                write(describe(review))
                if not review["ready"]: return
                if not messagebox.askyesno("MailHunt",f'Надіслати {len(review["ready"])} листів лише адресатам із підтвердженою маркетинговою згодою? Текст і адреси у попередньому перегляді.',parent=win): return
            else: review=None
            with closing(connect_db()) as con:
                prepare(con)
                opt=read_setting(con,OPTOUT,"")
                gmail=read_setting(con,GMAIL,"")
                addresses=[r["email"] for r in work_rows(con,True) if eligible(con,r["email"],marketing=True)]
            if not opt or (send and not gmail): raise ValueError("Налаштуйте Cloudflare та Gmail")
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win); return
        busy[0]=True
        state.configure(text="Виконується перевірка…")
        results=queue.Queue()
        def worker():
            try:
                with closing(OptoutClient(*load_config(opt))) as client, closing(connect_db()) as con:
                    prepare(con)
                    if send:
                        creds,sender=restore_credentials(gmail)
                        result=send_reviewed_batch(con,creds,sender,review,client)
                        msg="\n".join(a+" — "+b for a,b in result)
                    else:
                        count=0
                        for address in addresses:
                            with con: count+=int(sync_one(con,client,address))
                        msg=f"Перевірено: {len(addresses)} | Заблоковано: {count}"
                results.put(msg)
            except Exception:
                results.put("Операцію зупинено. Перевірте сервіс відписок, авторизацію та історію. Не повторюйте невизначені відправлення.")
        def poll():
            try: msg=results.get_nowait()
            except queue.Empty:
                win.after(200,poll); return
            busy[0]=False
            refresh(); write(msg)
        threading.Thread(target=worker,daemon=True).start()
        win.after(200,poll)
    def show_preview():
        try: write(describe(preview()))
        except Exception as exc: messagebox.showerror("MailHunt",str(exc),parent=win)
    mode.configure(command=refresh); search.bind("<KeyRelease>",refresh)
    for label,cmd in (("Оновити список",refresh),("Взяти в роботу",modify),("Прибрати з роботи",lambda:modify(True)),
                      ("Перевірити відписки черги",lambda:run(False)),("Попередній перегляд",show_preview),
                      ("Перевірити та надіслати погоджені",lambda:run(True))):
        ctk.CTkButton(panel,text=label,command=cmd).pack(anchor="w",pady=4)
    refresh()
    return refresh
