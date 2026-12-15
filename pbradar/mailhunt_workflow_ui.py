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

def build_workflow(win,panel,view="queue",on_edit=None,on_queue=None,on_import=None,on_designer=None):
    ctk.CTkLabel(panel,text="База email" if view=="contacts" else "Черга відправлення",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    ctk.CTkLabel(panel,text="Виберіть адреси і додайте до черги." if view=="contacts" else "Виберіть до 30 погоджених адрес. Напишіть лист або завантажте шаблон.",wraplength=760).pack(anchor="w")
    mode=ctk.CTkOptionMenu(panel,values=["Усі контакти","Клієнти CRM","Історія листування CRM","Інші контакти","Є згода","Очікують згоди","Стоп-лист"] if view=="contacts" else ["У роботі","Є згода","Очікують згоди","Стоп-лист"])
    mode.pack(anchor="w",pady=5)
    search=ctk.CTkEntry(panel,placeholder_text="Компанія або email")
    search.pack(fill="x",pady=5)
    actions=ctk.CTkFrame(panel,fg_color="transparent")
    actions.pack(fill="x",pady=5)
    box=ctk.CTkFrame(panel)
    box.pack(fill="x",pady=5)
    table=ttk.Treeview(box,style="MailHunt.Treeview",columns=("mark","company","email","crm","status","last_email"),show="headings",height=11,selectmode="none")
    for k,label,w in zip(("mark","company","email","crm","status","last_email"),("✓","Компанія","Email","Джерело","Згода на новини","Останній лист CRM"),(36,160,210,100,180,150)):
        table.heading(k,text=label); table.column(k,width=w,stretch=False)
    scroll=ctk.CTkScrollbar(box,orientation="vertical",command=table.yview)
    horizontal=ctk.CTkScrollbar(box,orientation="horizontal",command=table.xview)
    table.configure(yscrollcommand=scroll.set,xscrollcommand=horizontal.set)
    horizontal.pack(side="bottom",fill="x")
    scroll.pack(side="right",fill="y")
    table.pack(side="left",fill="x",expand=True)
    menu=ctk.CTkOptionMenu(panel,values=["—"])
    if view=="queue":
        ctk.CTkLabel(panel,text="Шаблон листа").pack(anchor="w")
        menu.pack(fill="x",pady=5)
        subject=ctk.CTkEntry(panel,placeholder_text="Тема листа")
        subject.pack(fill="x",pady=5)
        body=ctk.CTkTextbox(panel,height=200)
        body.pack(fill="x",pady=5)
        from .mailhunt_attachments_ui import build_files
        get_files,set_files=build_files(win,panel)
        rich=[None]
        rich_files=[None]
        editor_close=[None]
        def get_body():
            return rich[0] if rich[0] is not None else body.get("1.0","end-1c")
        def set_body(value):
            from .mailhunt_blocks import decode_blocks,plain_body
            from .mailhunt_attachments import signature
            rich[0]=value if decode_blocks(value) is not None else None
            rich_files[0]=signature(get_files()) if rich[0] is not None else None
            body.configure(state="normal")
            body.delete("1.0","end"); body.insert("1.0",plain_body(value))
            if rich[0] is not None: body.configure(state="disabled")
        def verify_design_files():
            from .mailhunt_attachments import signature
            if rich[0] is not None and rich_files[0]!=signature(get_files()):
                raise ValueError("Вкладення змінилися. Відкрийте HTML-редактор і підтвердіть розміщення зображень.")
        def edit_html():
            if on_designer:
                on_designer(); return
            from .mailhunt_html_editor import open_editor
            from .mailhunt_attachments import read_logo,signature
            if busy[0]: return
            if editor_close[0]: editor_close[0]()
            original=get_body(); files=get_files(); fingerprint=signature(files)
            with closing(connect_db()) as con:
                prepare(con)
                logo=read_logo(con)
            def applied(value):
                if busy[0] or get_body()!=original or signature(get_files())!=fingerprint:
                    messagebox.showerror("MailHunt","Лист або вкладення змінилися. Відкрийте редактор заново.",parent=win); return
                set_body(value)
            try: editor_close[0]=open_editor(win,original,files,logo,applied)
            except Exception as exc: messagebox.showerror("MailHunt",str(exc),parent=win)
        def save_design():
            from tkinter import simpledialog
            from .mailhunt_templates import save_template
            from .mailhunt_attachments import save_files
            from .mailhunt_blocks import check_images
            if busy[0]: return
            name=simpledialog.askstring("MailHunt","Назва нового шаблону",parent=win)
            if not name: return
            try:
                verify_design_files()
                files=get_files(); check_images(get_body(),files)
                with closing(connect_db()) as con:
                    prepare(con)
                    with con:
                        key=save_template(con,None,name,subject.get(),get_body())
                        save_files(con,"template",key,files)
                loaded_template[0]=key; refresh(); menu.set(name.strip())
            except Exception as exc: messagebox.showerror("MailHunt",str(exc),parent=win)
        toolbar=ctk.CTkFrame(panel,fg_color="transparent")
        toolbar.pack(fill="x",pady=5)
        def convert_plain():
            from .mailhunt_blocks import plain_body
            if not busy[0] and (rich[0] is None or messagebox.askyesno("MailHunt","Видалити форматування HTML?",parent=win)):
                set_body(plain_body(get_body()))
        for label,cmd in (("HTML-редактор",edit_html),("Зберегти як шаблон",save_design),("Звичайний текст",convert_plain)):
            ctk.CTkButton(toolbar,text=label,command=cmd).pack(side="left",padx=4)
    state=ctk.CTkLabel(panel,text="",wraplength=760)
    state.pack(anchor="w",pady=5)
    output=ctk.CTkTextbox(panel,height=160)
    if view=="queue": output.pack(fill="x",pady=5)
    output.configure(state="disabled")
    records={}; template_ids={}; busy=[False]; checked=set(); displayed={}
    def grant(address):
        from .mailhunt_consent import confirm_newsletter
        row=displayed[address]
        if row["status"] in ("Погоджено маркетинг","Стоп-лист"): return
        try:
            with closing(connect_db()) as con:
                prepare(con)
                with con:
                    confirm_newsletter(con,address,row["company"],row["source"],"manual","Оператор підтвердив фактичну згоду адресата на отримання новин.")
            refresh()
        except ValueError as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
    def mark_count():
        state.configure(text=f"Записів: {len(records)} · вибрано: {len(checked & set(records.values()))}")
    def click(event):
        if busy[0]: return
        key=table.identify_row(event.y)
        if key not in records: return
        address=records[key]
        if table.identify_column(event.x)=="#5":
            grant(address)
            return "break"
        if address in checked: checked.remove(address)
        else: checked.add(address)
        table.set(key,"mark","☑" if address in checked else "☐")
        mark_count()
    table.bind("<Button-1>",click)
    def select_all():
        if busy[0]: return
        checked.update(records.values())
        for key in records: table.set(key,"mark","☑")
        mark_count()
    def clear_selection():
        checked.clear()
        for key in records: table.set(key,"mark","☐")
        mark_count()
    def write(value):
        output.configure(state="normal")
        output.delete("1.0","end"); output.insert("1.0",value); output.configure(state="disabled")
    def refresh(*_):
        with closing(connect_db()) as con:
            prepare(con)
            data=work_rows(con,view=="queue")
            ts=[r for r in templates(con) if not r["id"].startswith("compose:")]
        needle=search.get().strip().casefold()
        choice=mode.get()
        data=[r for r in data if (choice!="Клієнти CRM" or r["crm"]) and (choice!="Інші контакти" or not r["crm"]) and needle in (r["company"]+" "+r["email"]).casefold()]
        if choice=="Історія листування CRM": data=[r for r in data if r["last_email"]]
        statuses={"Є згода":"Погоджено маркетинг","Очікують згоди":"Очікує згоди","Стоп-лист":"Стоп-лист"}
        if choice in statuses: data=[r for r in data if r["status"]==statuses[choice]]
        old=menu.get()
        template_ids.clear(); template_ids.update({r["name"]:r["id"] for r in ts})
        menu.configure(values=["Новий лист"]+list(template_ids))
        menu.set(old if old in template_ids else "Новий лист")
        table.delete(*table.get_children()); records.clear(); displayed.clear()
        for i,r in enumerate(data):
            key=str(i); records[key]=r["email"]
            displayed[r["email"]]=r
            table.insert("","end",iid=key,values=("☑" if r["email"] in checked else "☐",r["company"],r["email"],"Bitrix24" if r["crm"] else "LeadHunt / інше",("☑ Отримано" if r["status"]=="Погоджено маркетинг" else "Стоп-лист" if r["status"]=="Стоп-лист" else "☐ Отримано згоду"),r["last_email"] or "—"))
        checked.intersection_update(records.values())
        mark_count()
    def selected():
        return [a for a in records.values() if a in checked]
    def modify(remove=False):
        if busy[0]: return
        try:
            with closing(connect_db()) as con:
                prepare(con)
                with con:
                    addresses=selected()
                    if not addresses: raise ValueError("Виберіть адреси")
                    if remove: remove_work(con,addresses)
                    else:
                        for start in range(0,len(addresses),30): add_work(con,addresses[start:start+30])
            checked.clear()
            refresh()
            if not remove and on_queue: on_queue()
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
    loaded_template=[None]
    def load_composer(label):
        if busy[0]: return
        from .mailhunt_attachments import read_files
        with closing(connect_db()) as con:
            prepare(con)
            row=next((r for r in templates(con) if r["id"]==template_ids.get(label)),None)
            files=read_files(con,"template",row["id"]) if row else []
        if (subject.get() or get_body() or get_files()) and not messagebox.askyesno("MailHunt","Замінити поточний текст і вкладення?",parent=win):
            menu.set(next((n for n,k in template_ids.items() if k==loaded_template[0]),"Новий лист"))
            return
        subject.delete(0,"end"); set_body("")
        loaded_template[0]=row["id"] if row else None
        set_files(files)
        if row:
            subject.insert(0,row["subject"]); set_body(row["body"])
    if view=="queue":
        menu.configure(command=load_composer)
    def preview(repeats=None):
        verify_design_files()
        with closing(connect_db()) as con:
            prepare(con)
            from .mailhunt_composer import composer_key
            with con:
                key=composer_key(con,subject.get(),get_body(),get_files(),loaded_template[0])
            return review_batch(con,selected(),key,repeats)
    def describe(r):
        from .mailhunt_attachments import describe_files
        from .mailhunt_blocks import plain_body
        return describe_files(r["files"],r["logo"])+"\n\n"+ "Тема: "+r["subject"]+"\n\n"+plain_body(r["body"])+"\n\n[Персональне HTTPS-посилання відписки додається автоматично]\n\nГотові:\n"+"\n".join(r["ready"])+"\n\nВиключені:\n"+"\n".join(a+" — "+b for a,b in r["excluded"])
    def run(send=False,review=None):
        if busy[0]: return
        try:
            if send:
                if review is None:
                    show_preview()
                    return
                write(describe(review))
                if not review["ready"]: return
                if not messagebox.askyesno("MailHunt",f'Надіслати {len(review["ready"])} листів, з них повторно: {len(review["repeat_approved"])}?',parent=win): return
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
                        try:
                            from .mailhunt_crm_history import sync_pending
                            counts=sync_pending(con)
                            labels={"synced":"Записано в CRM","no_lead":"Ліда немає","ambiguous":"Кілька лідів","retry":"Очікує повтору","unknown":"Запис не підтверджено","not_configured":"CRM не підключено","portal_changed":"Інший портал"}
                            msg+="\n\nBitrix24: "+", ".join(f"{labels.get(k,k)}: {v}" for k,v in counts.items())
                        except Exception:
                            msg+="\nBitrix24: синхронізація відкладена; листи повторно не надсилаються."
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
        if busy[0]: return
        try: initial=preview()
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win); return
        dialog=ctk.CTkToplevel(win)
        dialog.title("MailHunt · Перегляд одержувачів")
        dialog.geometry("780x680")
        dialog.transient(win)
        dialog.grab_set()
        ctk.CTkLabel(dialog,text="Одержувачі · підтвердіть повторні листи окремо",font=(ctk.FONT,18,"bold")).pack(anchor="w",padx=12,pady=8)
        recipients=ctk.CTkScrollableFrame(dialog,height=260)
        recipients.pack(fill="both",expand=True,padx=12,pady=5)
        flags={}
        for address in initial["ready"]:
            ctk.CTkLabel(recipients,text=address+" · готовий").pack(anchor="w",pady=3)
        for address,reason in initial["excluded"]:
            if address in initial["repeat_candidates"]:
                flag=ctk.CTkCheckBox(recipients,text=address+" · надіслати повторно")
                flag.pack(anchor="w",pady=4)
                flags[address]=flag
            else:
                ctk.CTkLabel(recipients,text=address+" · "+reason,wraplength=680).pack(anchor="w",pady=3)
        body_preview=ctk.CTkTextbox(dialog,height=200)
        body_preview.pack(fill="both",expand=True,padx=12,pady=5)
        body_preview.insert("1.0",describe(initial))
        body_preview.configure(state="disabled")
        def approve():
            repeats={a:initial["repeat_candidates"][a] for a,flag in flags.items() if flag.get()}
            try:
                reviewed=preview(repeats)
                if any(reviewed[k]!=initial[k] for k in ("template_id","subject","body","file_signature","repeat_candidates")) or set(reviewed["ready"])|{a for a,_ in reviewed["excluded"]}!=set(initial["ready"])|{a for a,_ in initial["excluded"]}:
                    raise ValueError("Список або шаблон змінився. Відкрийте перегляд заново.")
                if not reviewed["ready"]:
                    raise ValueError("Немає адрес для надсилання")
            except Exception as exc:
                messagebox.showerror("MailHunt",str(exc),parent=dialog);return
            dialog.destroy()
            run(True,reviewed)
        ctk.CTkButton(dialog,text="Надіслати підтвердженим адресатам",command=approve).pack(anchor="e",padx=12,pady=10)
        write(describe(initial))
    mode.configure(command=refresh); search.bind("<KeyRelease>",refresh)
    def edit():
        items=selected()
        if len(items)!=1: messagebox.showinfo("MailHunt","Виберіть один контакт",parent=win); return
        if on_edit: on_edit(displayed[items[0]])
    def consent():
        if busy[0]: return
        items=selected()
        if len(items)>1:
            messagebox.showinfo("MailHunt","Виберіть один контакт або зніміть вибір для нової адреси.",parent=win); return
        from .mailhunt_consent_ui import open_consent
        row=displayed[items[0]] if items else {}
        open_consent(win,row.get("company",""),row.get("source",""),items,on_saved=refresh)
    buttons=[("Оновити",refresh),("Вибрати всі",select_all),("Зняти вибір",clear_selection)]
    if view=="contacts":
        buttons += [("Додати до черги",modify),("Картка",edit)]
        if on_import: buttons += [("Імпорт Bitrix24",on_import)]
    else: buttons += [("Прибрати з черги",lambda:modify(True))]
    for label,cmd in buttons:
        ctk.CTkButton(actions,text=label,width=100,command=cmd).pack(side="left",padx=3)
    consent_bar=ctk.CTkFrame(panel,fg_color="transparent")
    consent_bar.pack(fill="x",before=box,pady=4)
    ctk.CTkButton(consent_bar,text="Нова адреса / згода",command=consent).pack(side="left",padx=3)
    if view=="queue":
        commands=ctk.CTkFrame(panel,fg_color="transparent")
        commands.pack(fill="x",before=output,pady=5)
        for label,cmd in (("Перегляд і надсилання",show_preview),("Перевірити відписки",lambda:run(False))):
            ctk.CTkButton(commands,text=label,command=cmd).pack(side="left",padx=4)
    def accept_design(title,value,files):
        if busy[0]: raise ValueError("Зачекайте завершення поточної операції")
        if (subject.get() or get_body() or get_files()) and not messagebox.askyesno("MailHunt","Замінити поточний лист у черзі?",parent=win): return False
        subject.delete(0,"end");subject.insert(0,title)
        set_files(files);set_body(value);loaded_template[0]=None;menu.set("Новий лист")
        return True
    if view=="queue": win.mailhunt_accept_design=accept_design
    refresh()
    return refresh
