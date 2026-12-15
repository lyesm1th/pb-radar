"""MailHunt workspace with four primary tabs and separate configuration."""
from contextlib import closing
import queue
import threading
from pathlib import Path
from tkinter import messagebox, filedialog
from . import mailhunt_theme as ctk
from .workspace_theme import MAIL, workspace_switcher

from .core import connect_db, read_setting, write_setting
from .mailhunt_attachments import read_files,save_files,read_logo,logo_from_path
from .mailhunt_attachments_ui import build_files
from .bitrix_sync import Bitrix, unseal
from .mailhunt import TEMPLATES, init_schema, save_address, record_permission, suppress, save_draft, campaign_preview


def open_mailhunt(parent, company='', source='', phone_number=''):
    existing = getattr(parent, "_mailhunt_window", None)
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        if company or source or phone_number:
            existing.load_company(company, source, phone_number)
        return
    win = ctk.CTkToplevel(parent)
    parent._mailhunt_window = win
    win.title("MailHunt · LeadHunt Suite")
    win.configure(fg_color=ctk.BG)
    ctk.configure_tables(win)
    win.geometry("1120x820")
    win.minsize(850, 650)
    if getattr(parent, "window_icon", None):
        win.after(300, lambda: win.winfo_exists() and win.iconphoto(False, parent.window_icon))
    header = ctk.CTkFrame(win, border_width=1, border_color=MAIL.border)
    header.pack(fill="x", padx=24, pady=(16,8))
    if getattr(parent,"brand_logo",None):
        ctk.CTkLabel(header,text="",image=parent.brand_logo).pack(side="left",padx=(12,18),pady=8)
    heading = ctk.CTkFrame(header,fg_color="transparent")
    heading.pack(side="left",fill="x")
    ctk.CTkLabel(heading,text="MailHunt",font=(ctk.FONT,27,"bold")).pack(anchor="w")
    ctk.CTkLabel(heading,text="Поштовий модуль LeadHunt",text_color=ctk.MUTED).pack(anchor="w")
    def go_lead():
        parent.deiconify()
        parent.lift()
        parent.focus_force()
    workspace_switcher(header, "mail", go_lead).pack(side="right", padx=(4, 12), pady=6)


    tabs=ctk.CTkTabview(win,corner_radius=12,height=600)
    win.mailhunt_tabs=tabs
    tabs.pack(fill="both",expand=True,padx=20,pady=(0,16))
    panes={}
    for name in ("Контакти","Черга","Історія","Шаблони","Редактор"):
        tabs.add(name)
        pane=ctk.CTkFrame(tabs.tab(name)) if name=="Редактор" else ctk.CTkScrollableFrame(tabs.tab(name))
        pane.pack(fill="both",expand=True,padx=8,pady=8)
        panes[name]=pane
    def aux_panel(title):
        frame=ctk.CTkScrollableFrame(win)
        ctk.CTkButton(frame,text="← До основного вікна",command=lambda:show_main()).pack(anchor="w",pady=5)
        ctk.CTkLabel(frame,text=title,font=(ctk.FONT,22,"bold")).pack(anchor="w",pady=5)
        return frame
    editor_panel=aux_panel("Картка контакту")
    settings_panel=aux_panel("Налаштування")
    crm_panel=aux_panel("Імпорт Bitrix24")
    aux=[editor_panel,settings_panel,crm_panel]
    def show_aux(frame):
        tabs.pack_forget()
        for f in aux: f.pack_forget()
        frame.pack(fill="both",expand=True,padx=20,pady=(0,16))
    def show_main(name=None):
        for f in aux: f.pack_forget()
        tabs.pack(fill="both",expand=True,padx=20,pady=(0,16))
        if name: tabs.set(name)
        callback=callbacks.get(tabs.get())
        if callback: callback()
    callbacks={}
    ctk.CTkButton(header,text="⚙ Налаштування",width=135,command=lambda:show_aux(settings_panel)).pack(side="right",padx=8)
    panel=settings_panel
    def entry(label):
        ctk.CTkLabel(panel, text=label).pack(anchor="w", pady=(8, 2))
        e = ctk.CTkEntry(panel)
        e.pack(fill="x")
        return e

    from .mailhunt_gmail_ui import build_gmail_settings
    self_test=build_gmail_settings(win,panel)
    from .mailhunt_optout_ui import build_optout
    build_optout(win,panel)

    logo_status=ctk.CTkLabel(panel,text="")
    logo_status.pack(anchor="w",pady=5)
    def refresh_logo():
        with closing(connect_db()) as con:
            logo_status.configure(text="Логотип підпису: встановлено" if read_logo(con) else "Логотип підпису: не вибрано")
    def choose_logo():
        path=filedialog.askopenfilename(parent=win,filetypes=[("Зображення","*.png *.jpg *.jpeg *.webp *.bmp")])
        if not path: return
        try:
            with closing(connect_db()) as con, con:
                save_files(con,"settings","logo",[logo_from_path(path)])
                save_files(con,"settings","logo_disabled",[])
            refresh_logo()
        except Exception as exc: messagebox.showerror("MailHunt",str(exc),parent=win)
    def remove_logo():
        with closing(connect_db()) as con, con:
            save_files(con,"settings","logo",[])
            save_files(con,"settings","logo_disabled",[("disabled.txt","text/plain",b"1")])
        refresh_logo()
    ctk.CTkButton(panel,text="Вибрати логотип підпису",command=choose_logo).pack(anchor="w",pady=4)
    ctk.CTkButton(panel,text="Прибрати логотип",command=remove_logo).pack(anchor="w",pady=4)
    refresh_logo()
    panel=editor_panel
    ctk.CTkLabel(panel,text="Контакт та індивідуальний лист",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    email = entry("Email одержувача")
    company_name, source_url = company, source
    company = entry("Компанія")
    contact_phone = entry("Телефон компанії для звірки CRM")
    source = entry("Джерело контакту (URL або запис CRM)")
    from .mailhunt_contact_research import public_source,company_search_url
    import webbrowser
    def open_public_source():
        url=public_source(source.get())
        if url:
            webbrowser.open(url)
        else:
            messagebox.showinfo("MailHunt","Вкажіть публічний URL джерела без параметрів або відкрийте пошук компанії.",parent=win)
    def find_company_site():
        try:
            webbrowser.open(company_search_url(company.get()))
        except ValueError as exc:
            messagebox.showinfo("MailHunt",str(exc),parent=win)
    research=ctk.CTkFrame(panel,fg_color="transparent")
    research.pack(fill="x",pady=5)
    ctk.CTkButton(research,text="Відкрити джерело",command=open_public_source).pack(side="left",padx=3)
    ctk.CTkButton(research,text="Знайти сайт компанії",command=find_company_site).pack(side="left",padx=3)
    ctk.CTkLabel(panel,text="Перевірте корпоративну адресу у відкритому джерелі та внесіть її вручну. Це не підтверджує згоду на розсилку.",wraplength=700).pack(anchor="w")
    evidence = entry("Підтвердження дозволу (дата, запит або запис CRM)")
    choices = {"Не підтверджено": "", "Запит на матеріали": "requested_reply", "Згода на маркетинг": "marketing_opt_in"}
    permission = ctk.CTkOptionMenu(panel, values=list(choices))
    permission.pack(anchor="w", pady=8)
    subject = entry("Тема")
    ctk.CTkLabel(panel, text="Текст листа").pack(anchor="w")
    body = ctk.CTkTextbox(panel, height=180)
    body.pack(fill="x")
    get_files,set_files=build_files(win,panel)

    def replace_entry(widget, value):
        widget.delete(0, "end")
        widget.insert(0, value)

    selected_template=[None]
    from .mailhunt_templates import init_templates,link_draft
    def load_company(name, url, phone_value='', confirm=True):
        if confirm and any((email.get(), company.get(), contact_phone.get(), source.get(), evidence.get(),
                            subject.get(), body.get("1.0", "end-1c").strip())):
            if not messagebox.askyesno("MailHunt", "Замінити поточну незбережену форму?",
                                       parent=win):
                return False
        for widget, value in ((email, ""), (company, name), (contact_phone, phone_value), (source, url),
                              (evidence, ""), (subject, "")):
            replace_entry(widget, value)
        set_files([])
        selected_template[0]=None
        permission.set("Не підтверджено")
        body.delete("1.0", "end")
        return True

    win.load_company = lambda name,url,number="": (show_aux(editor_panel), load_company(name,url,number))
    load_company(company_name, source_url, phone_number, confirm=False)
    if company_name or source_url or phone_number:
        show_aux(editor_panel)

    def apply_template(name):
        from .mailhunt_templates import templates
        with closing(connect_db()) as con:
            with con:
                init_templates(con)
                row=next((r for r in templates(con) if r["name"]==name),None)
        if not row:
            messagebox.showinfo("MailHunt","Виберіть актуальний шаблон у вкладці Шаблони",parent=win)
            return
        selected_template[0]=row["id"]
        with closing(connect_db()) as con: set_files(read_files(con,"template",row["id"]))
        title, text = row["subject"],row["body"]
        subject.delete(0, "end")
        subject.insert(0, title)
        body.delete("1.0", "end")
        body.insert("1.0", text)

    ctk.CTkOptionMenu(panel, values=list(TEMPLATES), command=apply_template).pack(anchor="w", pady=8)
    history = ctk.CTkOptionMenu(panel, values=["Чернеток ще немає"])
    draft_rows = {}

    def refresh():
        with closing(connect_db()) as con:
            init_schema(con)
            rows = con.execute("SELECT id,email,subject,created_at FROM mh_drafts ORDER BY id DESC LIMIT 50").fetchall()
        draft_rows.clear()
        draft_rows.update({f"#{r[0]} | {r[1]} | {r[2]}": r[0] for r in rows})
        values = list(draft_rows) or ["Чернеток ще немає"]
        history.configure(values=values)
        history.set(values[0])

    def restore_draft():
        draft_id = draft_rows.get(history.get())
        if draft_id is None:
            return
        if not messagebox.askyesno("MailHunt", "Відкрити збережену чернетку замість поточної форми?", parent=win):
            return
        with closing(connect_db()) as con:
            init_schema(con)
            row = con.execute("""SELECT d.email,d.subject,d.body,a.company,a.source,a.basis,a.evidence
                FROM mh_drafts d LEFT JOIN mh_addresses a ON a.email=d.email WHERE d.id=?""",
                (draft_id,)).fetchone()
        if not row:
            refresh()
            return
        with closing(connect_db()) as con:
            with con:
                init_templates(con)
                link=con.execute("SELECT template_id FROM mh_draft_templates WHERE draft_id=?",(draft_id,)).fetchone()
        with closing(connect_db()) as con: set_files(read_files(con,"draft",draft_id))
        selected_template[0]=link[0] if link else None
        replace_entry(contact_phone, "")
        for widget, value in ((email, row[0]), (subject, row[1]), (company, row[3] or ""),
                              (source, row[4] or ""), (evidence, row[6] or "")):
            replace_entry(widget, value)
        permission.set(next((label for label, basis in choices.items() if basis == row[5]),
                            "Не підтверджено"))
        body.delete("1.0", "end")
        body.insert("1.0", row[2])

    def action(kind):
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    address = save_address(con, email.get(), company.get(), source.get())
                    if kind == "permission":
                        record_permission(con, address, choices[permission.get()], evidence.get())
                    elif kind == "suppress":
                        suppress(con, address, evidence.get())
                    elif kind == "draft":
                        init_templates(con)
                        draft_id=save_draft(con, address, subject.get(), body.get("1.0", "end-1c"))
                        link_draft(con,draft_id,selected_template[0])
                        save_files(con,"draft",draft_id,get_files())
                        logo=read_logo(con)
                        save_files(con,"draft_logo",draft_id,[logo] if logo else [])
            refresh()
            messagebox.showinfo("MailHunt", "Збережено локально. Лист не відправлено.", parent=win)
        except Exception as exc:
            messagebox.showerror("MailHunt", str(exc), parent=win)

    buttons = ctk.CTkFrame(panel, fg_color="transparent")
    buttons.pack(fill="x", pady=6)
    for title, kind in [("Зберегти контакт", "contact"), ("Записати дозвіл", "permission"),
                        ("Зберегти нову чернетку", "draft"), ("Стоп-лист", "suppress")]:
        ctk.CTkButton(buttons, text=title, width=130, command=lambda k=kind: action(k)).pack(side="left", padx=3)
    ctk.CTkLabel(panel, text="Останні чернетки").pack(anchor="w", pady=(10, 2))
    history.pack(fill="x")
    ctk.CTkButton(panel, text="Відкрити чернетку", command=restore_draft).pack(anchor="w", pady=8)
    from .mailhunt_gmail_ui import build_gmail_draft_send
    build_gmail_draft_send(win,panel,lambda: draft_rows.get(history.get()))
    from .mailhunt_crm_identity_ui import build_identity
    build_identity(win,panel,email.get,contact_phone.get)
    from .mailhunt_templates_ui import build_templates,build_feedback
    def use_saved_template(row):
        if (subject.get() or body.get("1.0","end-1c").strip()) and not messagebox.askyesno("MailHunt","Замінити текст листа?",parent=win):
            return
        selected_template[0]=row["id"]
        with closing(connect_db()) as con: set_files(read_files(con,"template",row["id"]))
        replace_entry(subject,row["subject"])
        body.delete("1.0","end")
        body.insert("1.0",row["body"])
        show_aux(editor_panel)

    def open_row(row):
        if not load_company(row["company"],row["source"]): return
        replace_entry(email,row["email"])
        with closing(connect_db()) as con:
            init_schema(con)
            record=con.execute("SELECT basis,evidence FROM mh_addresses WHERE email=?",(row["email"],)).fetchone()
        if record:
            permission.set(next((label for label,basis in choices.items() if basis==record[0]),"Не підтверджено"))
            replace_entry(evidence,record[1])
        show_aux(editor_panel)
    from .mailhunt_workflow_ui import build_workflow
    refresh_contacts=build_workflow(win,panes["Контакти"],view="contacts",on_edit=open_row,on_queue=lambda:show_main("Черга"),on_import=lambda:show_aux(crm_panel))
    ctk.CTkButton(panes["Контакти"],text="Новий контакт",command=lambda:(load_company("","",confirm=False),show_aux(editor_panel))).pack(anchor="w",pady=5)
    def import_consent_file():
        from .mailhunt_import import consent_csv_rows,import_consents
        path=filedialog.askopenfilename(parent=win,filetypes=[("CSV","*.csv")])
        if not path: return
        if not messagebox.askyesno("MailHunt","Імпортувати лише зафіксовані дозволи на новини з CSV (email, consent, evidence)? Стоп-лист залишиться без змін.",parent=win): return
        try:
            with open(path,encoding="utf-8-sig",newline="") as stream:
                rows=list(consent_csv_rows(stream))
            with closing(connect_db()) as con:
                init_schema(con)
                with con: report=import_consents(con,rows)
            refresh_contacts()
            messagebox.showinfo("MailHunt",f"Підтверджено: {report['confirmed']} · стоп-лист: {report['blocked']} · немає у базі: {report['missing']} · некоректні: {report['invalid']}",parent=win)
        except (OSError,ValueError):
            messagebox.showerror("MailHunt","Не вдалося імпортувати підтвердження. Потрібен CSV з email, consent, evidence.",parent=win)
    ctk.CTkButton(panes["Контакти"],text="Імпорт підтверджених згод CSV",command=import_consent_file).pack(anchor="w",pady=5)
    ctk.CTkButton(panes["Черга"],text="Тест Gmail на підключену скриньку",command=lambda:(show_aux(settings_panel),self_test())).pack(anchor="w",pady=5)
    refresh_queue=build_workflow(win,panes["Черга"],view="queue",on_designer=lambda:show_main("Редактор"))
    refresh_templates=build_templates(win,panes["Шаблони"],use_saved_template)
    from .mailhunt_native_designer import build_designer
    def queue_design(title,body,files):
        if win.mailhunt_accept_design(title,body,files): show_main("Черга")
    refresh_designer=build_designer(win,panes["Редактор"],queue_design)
    from .mailhunt_history_ui import build_history
    refresh_history=build_history(win,panes["Історія"])
    refresh_feedback=build_feedback(win,panes["Історія"])
    from .mailhunt_replies_ui import build_replies
    build_replies(win,panes["Історія"])
    from .mailhunt_crm_clients_ui import build_crm_clients
    def use_crm_contact(row):
        from .core import parse_ua_phones
        phones=parse_ua_phones(" ".join(row["phones"]))
        if not load_company(row["company"] or row["person"] or row["title"], "Bitrix24 {} #{}".format(row["kind"],row["entity_id"]), phones[0] if phones else ""):
            return
        replace_entry(email,row["email"])
        show_aux(editor_panel)
    build_crm_clients(win,crm_panel,use_crm_contact,on_import=lambda:refresh_contacts())

    def refresh_all_history():
        refresh_history()
        refresh_feedback()
    callbacks.update({"Контакти":refresh_contacts,"Черга":refresh_queue,"Історія":refresh_all_history,"Редактор":refresh_designer})
    tabs.configure(command=lambda:callbacks.get(tabs.get(),lambda:None)())
    refresh()
    if not (company_name or source_url or phone_number):
        show_main("Контакти")
