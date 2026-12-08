"""Editable local templates and manual feedback, independent of mail provider."""
from contextlib import closing
from tkinter import messagebox
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt import init_schema
from .mailhunt_attachments import read_files,save_files
from .mailhunt_attachments_ui import build_files
from .mailhunt_gmail import init_individual_log
from .mailhunt_templates import init_templates,templates,save_template,feedback_rows,record_optout


def build_templates(win,panel,on_apply):
    selected=[None]
    records={}
    rich=[None]
    rich_files=[None]
    menu=ctk.CTkOptionMenu(panel,values=["—"])
    menu.pack(fill="x",pady=8)
    inputs=[]
    for label in ("Назва шаблону","Тема листа"):
        ctk.CTkLabel(panel,text=label).pack(anchor="w")
        e=ctk.CTkEntry(panel)
        e.pack(fill="x",pady=4)
        inputs.append(e)
    name,subject=inputs
    body=ctk.CTkTextbox(panel,height=240)
    body.pack(fill="x",pady=8)
    get_files,set_files=build_files(win,panel)
    def fill(row=None):
        selected[0]=row["id"] if row else None
        for e,field in ((name,"name"),(subject,"subject")):
            e.delete(0,"end")
            if row: e.insert(0,row[field])
        from .mailhunt_blocks import decode_blocks,plain_body
        from .mailhunt_attachments import signature
        value=row["body"] if row else ""
        rich[0]=value if decode_blocks(value) is not None else None
        body.configure(state="normal")
        body.delete("1.0","end")
        body.insert("1.0",plain_body(value))
        if rich[0] is not None: body.configure(state="disabled")
        with closing(connect_db()) as con:
            set_files(read_files(con,"template",row["id"]) if row else [])
        rich_files[0]=signature(get_files())
    def refresh(key=None):
        with closing(connect_db()) as con:
            with con:
                init_templates(con)
                rows=templates(con)
        records.clear()
        records.update({r["name"]:r for r in rows})
        menu.configure(values=list(records) or ["—"])
        row=next((r for r in rows if r["id"]==key),None)
        if row is None and rows: row=rows[0]
        menu.set(row["name"] if row else "—")
        fill(row)
    def choose(label):
        fill(records.get(label))
    menu.configure(command=choose)
    def save():
        try:
            from .mailhunt_attachments import signature
            if rich[0] is not None and rich_files[0]!=signature(get_files()):
                messagebox.showerror("MailHunt","Змінюйте зображення HTML-шаблону через редактор у черзі.",parent=win); return
            with closing(connect_db()) as con:
                with con:
                    init_templates(con)
                    key=save_template(con,selected[0],name.get(),subject.get(),rich[0] if rich[0] is not None else body.get("1.0","end-1c"))
                    save_files(con,"template",key,get_files())
            refresh(key)
        except Exception:
            messagebox.showerror("MailHunt","Не вдалося зберегти. Перевірте поля та унікальність назви.",parent=win)
    def apply():
        row=next((r for r in records.values() if r["id"]==selected[0]),None)
        if row is None:
            messagebox.showinfo("MailHunt","Спочатку збережіть шаблон",parent=win)
            return
        on_apply(row)
    for label,cmd in (("Новий шаблон",lambda:fill()),("Зберегти шаблон",save),("Вставити збережений шаблон у контакт",apply)):
        ctk.CTkButton(panel,text=label,command=cmd).pack(anchor="w",pady=5)
    ctk.CTkLabel(panel,text="HTML-шаблони редагуйте через HTML-редактор у черзі. Редагування не змінює ID шаблону.",wraplength=680).pack(anchor="w")
    refresh()


def build_feedback(win,panel):
    ctk.CTkLabel(panel,text="Підписки та відмови",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    ctk.CTkLabel(panel,text="Реєструйте отримані відмови вручну. Gmail не зчитується автоматично. Мовчання не є згодою.",wraplength=680).pack(anchor="w")
    email=ctk.CTkEntry(panel,placeholder_text="Email одержувача")
    email.pack(fill="x",pady=5)
    evidence=ctk.CTkEntry(panel,placeholder_text="Причина / джерело відмови")
    evidence.pack(fill="x",pady=5)
    groups=["Усі","Погоджені","Запит на матеріали","Очікують згоди","Стоп-лист"]
    choice=ctk.CTkOptionMenu(panel,values=groups)
    choice.pack(anchor="w",pady=5)
    status=ctk.CTkLabel(panel,text="",wraplength=680)
    status.pack(anchor="w")
    output=ctk.CTkTextbox(panel,height=300)
    output.pack(fill="x",pady=8)
    def refresh(*_):
        with closing(connect_db()) as con:
            init_schema(con)
            init_individual_log(con)
            rows=feedback_rows(con)
        counts={g:sum(r["status"]==g for r in rows) for g in groups[1:]}
        status.configure(text=" | ".join(f"{g}: {n}" for g,n in counts.items()))
        shown=[r for r in rows if choice.get() in ("Усі",r["status"])]
        output.configure(state="normal")
        output.delete("1.0","end")
        output.insert("1.0","\n".join(f'{r["email"]} | {r["company"]} | {r["status"]} | Gmail прийняв: {r["accepted"]} | Невизначені: {r["uncertain"]} | {r["reason"]}' for r in shown[:500]) or "Немає записів")
        output.configure(state="disabled")
    def block():
        if not messagebox.askyesno("MailHunt","Додати адресу до постійного стоп-листа всіх кампаній?",parent=win): return
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    record_optout(con,email.get(),evidence.get())
            refresh()
        except Exception:
            messagebox.showerror("MailHunt","Вкажіть коректну адресу та причину",parent=win)
    choice.configure(command=refresh)
    ctk.CTkButton(panel,text="Зафіксувати відмову",command=block).pack(anchor="w",pady=5)
    ctk.CTkButton(panel,text="Оновити статуси",command=refresh).pack(anchor="w",pady=5)
    refresh()
    return refresh
