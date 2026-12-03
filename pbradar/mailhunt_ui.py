"""MailHunt workspace embedded in LeadHunt; local-only preview."""
from contextlib import closing
import queue
import threading
from pathlib import Path
from tkinter import messagebox, filedialog
from . import mailhunt_theme as ctk

from .core import connect_db, read_setting, write_setting
from .mailhunt_secrets import SETTING, seal_key, unseal_key
from .mailhunt_import import import_rows, csv_rows, bitrix_rows, consent_csv_rows, import_consents
from .mailhunt_queue import init_queue, merge_suppression, prepare_queue
from .mailhunt_campaigns import (init_campaigns, save_campaign, campaign_status,
                                 get_campaign, save_details, preview_html, readiness)
from .bitrix_sync import Bitrix, unseal
from .mailhunt_brevo import BrevoClient, BrevoError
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
    win.title("LeadHunt · MailHunt")
    win.configure(fg_color=ctk.BG)
    win.geometry("1120x820")
    win.minsize(850, 650)
    if getattr(parent, "window_icon", None):
        win.after(300, lambda: win.winfo_exists() and win.iconphoto(False, parent.window_icon))
    header = ctk.CTkFrame(win, fg_color="transparent")
    header.pack(fill="x", padx=24, pady=(16,8))
    if getattr(parent,"brand_logo",None):
        ctk.CTkLabel(header,text="",image=parent.brand_logo).pack(side="left",padx=(0,18))
    heading = ctk.CTkFrame(header,fg_color="transparent")
    heading.pack(side="left",fill="x")
    ctk.CTkLabel(heading,text="MailHunt",font=(ctk.FONT,27,"bold")).pack(anchor="w")
    ctk.CTkLabel(heading,text="Поштовий модуль LeadHunt",text_color=ctk.MUTED).pack(anchor="w")
    ctk.CTkLabel(header,text="BETA",text_color="#f4bc65",fg_color=ctk.PANEL_RAISED,corner_radius=8,
                 width=65,height=30,font=(ctk.FONT,11,"bold")).pack(side="right")

    tabs=ctk.CTkTabview(win,corner_radius=12,height=600)
    win.mailhunt_tabs=tabs
    tabs.pack(fill="both",expand=True,padx=20,pady=(0,16))
    panes={}
    for name in ("Контакти","Клієнти Bitrix24","У роботі","Кампанії","Шаблони","Підписки","Статистика","Налаштування"):
        tabs.add(name)
        pane=ctk.CTkScrollableFrame(tabs.tab(name))
        pane.pack(fill="both",expand=True,padx=8,pady=8)
        panes[name]=pane
    panel=panes["Налаштування"]
    tabs.set("Налаштування")

    def entry(label):
        ctk.CTkLabel(panel, text=label).pack(anchor="w", pady=(8, 2))
        e = ctk.CTkEntry(panel)
        e.pack(fill="x")
        return e

    from .mailhunt_gmail_ui import build_gmail_settings
    build_gmail_settings(win,panel)
    from .mailhunt_optout_ui import build_optout
    build_optout(win,panel)

    provider = ctk.CTkFrame(panel)
    provider.pack(fill="x", pady=12)
    ctk.CTkLabel(provider, text="Brevo · підключення", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=12, pady=8)
    ctk.CTkLabel(provider, text="Ключ зберігається лише за вашою згодою, зашифрований Windows DPAPI.").pack(anchor="w", padx=12)
    key_entry = ctk.CTkEntry(provider, show="*", placeholder_text="API-ключ Brevo")
    key_entry.pack(fill="x", padx=12, pady=6)
    remember = ctk.CTkCheckBox(provider, text="Запам’ятати ключ на цьому ПК")
    remember.pack(anchor="w", padx=12, pady=6)
    with closing(connect_db()) as con:
        saved = bool(read_setting(con, SETTING, ""))
    status = ctk.CTkLabel(provider, text="Ключ збережено · не перевірено" if saved else "Не підключено", wraplength=700, justify="left")
    status.pack(anchor="w", padx=12, pady=8)
    results = queue.Queue()

    def check_brevo():
        secret = key_entry.get()
        try:
            if not secret.strip():
                with closing(connect_db()) as con:
                    encrypted = read_setting(con, SETTING, "")
                if not encrypted:
                    status.configure(text="Введіть API-ключ")
                    return
                secret = unseal_key(encrypted)
            store = bool(remember.get())
        except Exception:
            status.configure(text="Не вдалося відкрити ключ. Введіть його заново.")
            return
        key_entry.delete(0, "end")
        check_btn.configure(state="disabled")
        forget_btn.configure(state="disabled")
        status.configure(text="Перевірка Brevo…")

        def work():
            client = None
            try:
                client = BrevoClient(secret)
                data = client.inspect()
                if store:
                    try:
                        with closing(connect_db()) as con:
                            with con:
                                write_setting(con, SETTING, seal_key(secret))
                        data["storage"] = "Ключ збережено у Windows DPAPI."
                    except Exception:
                        data["storage"] = "Ключ не збережено: сховище Windows недоступне."
                results.put(("ok", data))
            except BrevoError as exc:
                results.put(("error", str(exc)))
            except Exception:
                results.put(("error", "Неочікувана помилка підключення"))
            finally:
                if client is not None:
                    client.close()

        threading.Thread(target=work, daemon=True).start()
        win.after(120, poll_brevo)

    def poll_brevo():
        try:
            kind, data = results.get_nowait()
        except queue.Empty:
            win.after(120, poll_brevo)
            return
        check_btn.configure(state="normal")
        forget_btn.configure(state="normal")
        if kind == "error":
            status.configure(text=data)
            return
        lines = ["API доступний · " + data["email"]]
        if data.get("storage"):
            lines.append(data["storage"])
        for plan in data["plans"]:
            lines.append(f"Тариф: {plan['type']} | {plan['creditsType']}: {plan['credits']}")
        lines.append("Відправники:")
        lines.extend(f"{x['email']} — {'активний' if x['active'] else 'неактивний'}" for x in data["senders"])
        if not data["senders"]:
            lines.append("Відправників ще немає")
        lines.append("Перевірте автентифікацію домену та виконайте тест власної скриньки.")
        status.configure(text="\n".join(lines))

    check_btn = ctk.CTkButton(provider, text="Перевірити акаунт Brevo", command=check_brevo)
    check_btn.pack(anchor="w", padx=12, pady=(0, 10))

    def forget_key():
        try:
            with closing(connect_db()) as con:
                with con:
                    write_setting(con, SETTING, "")
            key_entry.delete(0, "end")
            remember.deselect()
            status.configure(text="Збережений ключ видалено. Не підключено.")
        except Exception:
            status.configure(text="Не вдалося видалити збережений ключ.")

    forget_btn = ctk.CTkButton(provider, text="Видалити збережений ключ", command=forget_key)
    forget_btn.pack(anchor="w", padx=12, pady=(0, 10))

    from .mailhunt_test_ui import build_self_test
    build_self_test(win, panel)

    panel=panes["Контакти"]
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
        selected_template[0]=None
        permission.set("Не підтверджено")
        body.delete("1.0", "end")
        return True

    win.load_company = lambda name,url,number="": (tabs.set("Контакти"), load_company(name,url,number))
    load_company(company_name, source_url, phone_number, confirm=False)
    if company_name or source_url or phone_number:
        tabs.set("Контакти")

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
        replace_entry(subject,row["subject"])
        body.delete("1.0","end")
        body.insert("1.0",row["body"])
        tabs.set("Контакти")
    build_templates(win,panes["Шаблони"],use_saved_template)
    refresh_feedback=build_feedback(win,panes["Підписки"])
    from .mailhunt_replies_ui import build_replies
    build_replies(win,panes["Підписки"])
    from .mailhunt_crm_clients_ui import build_crm_clients
    def use_crm_contact(row):
        from .core import parse_ua_phones
        phones=parse_ua_phones(" ".join(row["phones"]))
        if not load_company(row["company"] or row["person"] or row["title"], "Bitrix24 {} #{}".format(row["kind"],row["entity_id"]), phones[0] if phones else ""):
            return
        replace_entry(email,row["email"])
        tabs.set("Контакти")
    build_crm_clients(win,panes["Клієнти Bitrix24"],use_crm_contact)
    from .mailhunt_workflow_ui import build_workflow
    refresh_workflow=build_workflow(win,panes["У роботі"])
    panel=panes["Кампанії"]
    ctk.CTkLabel(panel, text="Аудиторія кампанії · попередній перегляд",
                 font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(15, 2))
    company_filter = entry("Фільтр за назвою компанії (порожньо = усі)")
    audience = ctk.CTkTextbox(panel, height=160)
    audience.pack(fill="x", pady=6)
    audience.configure(state="disabled")

    def preview_audience():
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                groups = campaign_preview(con, company_filter.get())
            labels = {"eligible": "Дозволено маркетинг", "missing_permission": "Без згоди на маркетинг",
                      "suppressed": "Стоп-лист"}
            lines = []
            for key, rows in groups.items():
                lines.append(f"{labels[key]}: {len(rows)}")
                lines.extend(f"  {address} — {name}" for address, name in rows[:25])
                if len(rows) > 25:
                    lines.append(f"  … ще {len(rows) - 25}")
            audience.configure(state="normal")
            audience.delete("1.0", "end")
            audience.insert("1.0", "\n".join(lines))
            audience.configure(state="disabled")
        except Exception as exc:
            messagebox.showerror("MailHunt", str(exc), parent=win)

    ctk.CTkButton(panel, text="Перевірити аудиторію", command=preview_audience).pack(anchor="w")

    def import_csv():
        path = filedialog.askopenfilename(parent=win, filetypes=[("CSV", "*.csv")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig", newline="") as stream:
                rows = list(csv_rows(stream))
            if not messagebox.askyesno("MailHunt", f"Імпортувати локально {len(rows)} рядків? Згода на розсилку не додається.", parent=win):
                return
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    counts = import_rows(con, rows)
            preview_audience()
            messagebox.showinfo("MailHunt", f"Нових: {counts['imported']} | Наявних: {counts['existing']} | Некоректних: {counts['invalid']}", parent=win)
        except Exception:
            messagebox.showerror("MailHunt", "Не вдалося імпортувати CSV. Перевірте кодування UTF-8 та колонку email.", parent=win)

    crm_results = queue.Queue()

    def import_crm():
        if not messagebox.askyesno("MailHunt", "Зчитати контакти та компанії, призначені користувачу збереженого вебхука Bitrix24? Дані залишаться локально; CRM не змінюється.", parent=win):
            return
        crm_btn.configure(state="disabled")

        def work():
            api = None
            try:
                with closing(connect_db()) as con:
                    encrypted = read_setting(con, "bitrix_webhook_dpapi", "")
                if not encrypted:
                    crm_results.put(("error", "Спочатку налаштуйте Bitrix24 у LeadHunt."))
                    return
                api = Bitrix(unseal(encrypted))
                manager = api.profile()["ID"]
                rows = list(bitrix_rows(api, manager))
                crm_results.put(("ok", rows))
            except Exception:
                crm_results.put(("error", "Не вдалося отримати повний список із Bitrix24. Нічого не імпортовано."))
            finally:
                if api is not None:
                    api.session.close()

        threading.Thread(target=work, daemon=True).start()
        win.after(120, poll_crm)

    def poll_crm():
        try:
            kind, data = crm_results.get_nowait()
        except queue.Empty:
            win.after(120, poll_crm)
            return
        crm_btn.configure(state="normal")
        if kind == "error":
            messagebox.showerror("MailHunt", data, parent=win)
            return
        if not messagebox.askyesno("MailHunt", f"Отримано {len(data)} email-записів. Зберегти локально без автоматичного надання згоди?", parent=win):
            return
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    counts = import_rows(con, data)
            preview_audience()
            messagebox.showinfo("MailHunt", f"Нових: {counts['imported']} | Наявних: {counts['existing']} | Некоректних: {counts['invalid']}", parent=win)
        except Exception:
            messagebox.showerror("MailHunt", "Не вдалося зберегти імпорт.", parent=win)

    def load_consents():
        path = filedialog.askopenfilename(parent=win,filetypes=[("CSV","*.csv")])
        if not path:
            return
        try:
            with open(path,encoding="utf-8-sig",newline="") as stream:
                records = list(consent_csv_rows(stream))
            if not messagebox.askyesno("MailHunt",f"Імпортувати {len(records)} записів? Підтвердіть, що це справжні докази маркетингової згоди, отримані з дозволеного джерела, а не список публічних email.",parent=win):
                return
            with closing(connect_db()) as con:
                init_schema(con)
                with con:
                    counts = import_consents(con,records)
            preview_audience()
            show_campaign()
            messagebox.showinfo("MailHunt",f"Підтверджено: {counts['confirmed']} | Стоп-лист: {counts['blocked']} | Відсутні: {counts['missing']} | Некоректні: {counts['invalid']} | Дублі: {counts['duplicate']}",parent=win)
        except Exception:
            messagebox.showerror("MailHunt","Не вдалося імпортувати докази згоди. Потрібні колонки email, consent, evidence.",parent=win)

    panel=panes["Контакти"]
    ctk.CTkButton(panel,text="Імпорт підтверджень згоди CSV",command=load_consents).pack(anchor="w",pady=5)
    ctk.CTkButton(panel, text="Імпорт CSV", command=import_csv).pack(anchor="w", pady=5)
    crm_btn = ctk.CTkButton(panel, text="Імпорт моїх контактів Bitrix24", command=import_crm)
    crm_btn.pack(anchor="w", pady=5)

    panel=panes["Кампанії"]
    ctk.CTkLabel(panel, text="Плани кампаній · локальний редактор",
                 font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(15, 2))
    campaign_name = entry("Назва кампанії")
    campaign_subject = entry("Тема кампанії")
    ctk.CTkLabel(panel,text="Текст кампанії").pack(anchor="w",pady=(8,2))
    campaign_body=ctk.CTkTextbox(panel,height=180)
    campaign_body.pack(fill="x")
    def apply_campaign_template(name):
        if (campaign_subject.get() or campaign_body.get("1.0","end-1c").strip()) and not messagebox.askyesno("MailHunt","Замінити текст кампанії шаблоном?",parent=win):
            return
        title,text=TEMPLATES[name]
        replace_entry(campaign_subject,title)
        campaign_body.delete("1.0","end")
        campaign_body.insert("1.0",text)
    ctk.CTkOptionMenu(panel,values=list(TEMPLATES),command=apply_campaign_template).pack(anchor="w",pady=8)
    campaign_list = ctk.CTkOptionMenu(panel, values=["Кампаній ще немає"])
    campaign_list.pack(fill="x", pady=6)
    campaign_ids = {}
    campaign_info = ctk.CTkLabel(panel, text="Не вибрано", wraplength=700)
    campaign_info.pack(anchor="w")

    def refresh_campaigns():
        with closing(connect_db()) as con:
            init_schema(con)
            init_campaigns(con)
            rows = con.execute("SELECT id,name FROM mh_campaigns ORDER BY id DESC LIMIT 100").fetchall()
        campaign_ids.clear()
        campaign_ids.update({f"#{r[0]} | {r[1]}": r[0] for r in rows})
        values = list(campaign_ids) or ["Кампаній ще немає"]
        campaign_list.configure(values=values)
        campaign_list.set(values[0])
        show_campaign()

    def show_campaign(_choice=None):
        campaign_id = campaign_ids.get(campaign_list.get())
        if campaign_id is None:
            campaign_info.configure(text="Не вибрано")
            return
        with closing(connect_db()) as con:
            init_schema(con)
            init_campaigns(con)
            stats = campaign_status(con, campaign_id)
        campaign_info.configure(text=f"У плані: {stats['total']} | Дозволено зараз: {stats['eligible']} | Виключено: {stats['excluded']}")

    def create_campaign():
        if not messagebox.askyesno("MailHunt", "Зберегти локальний план за поточним фільтром, темою і текстом? Жоден лист не відправиться.", parent=win):
            return
        try:
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                with con:
                    _, count = save_campaign(con, campaign_name.get(), campaign_subject.get(),
                                             campaign_body.get("1.0", "end-1c"), company_filter.get())
            refresh_campaigns()
            messagebox.showinfo("MailHunt", f"План збережено: {count} дозволених адрес.", parent=win)
        except ValueError as exc:
            messagebox.showerror("MailHunt", str(exc), parent=win)
        except Exception:
            messagebox.showerror("MailHunt", "Не вдалося зберегти план.", parent=win)

    campaign_list.configure(command=show_campaign)
    ctk.CTkButton(panel, text="Зберегти план кампанії", command=create_campaign).pack(anchor="w", pady=5)
    ctk.CTkButton(panel, text="Оновити перевірку плану", command=show_campaign).pack(anchor="w", pady=5)
    cta_label = entry("Текст кнопки (необов’язково)")
    cta_url = entry("Посилання кнопки на wisniowski.pl.ua")
    scheduled = entry("Запланований час ISO 8601 (наприклад 2026-12-10T10:00+02:00)")
    ctk.CTkLabel(panel, text="Розклад зберігається локально; для виконання передайте погоджену кампанію Brevo.",
                 text_color="#f4bc65", wraplength=700).pack(anchor="w", pady=6)

    def selected_campaign():
        cid = campaign_ids.get(campaign_list.get())
        if cid is None:
            raise ValueError("Виберіть збережену кампанію")
        return cid

    def open_campaign():
        try:
            cid = selected_campaign()
            if not messagebox.askyesno("MailHunt", "Завантажити збережений текст кампанії замість поточної форми?", parent=win):
                return
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                item = get_campaign(con, cid)
            for widget, value in ((campaign_name,item["name"]), (campaign_subject,item["subject"]),
                                  (company_filter,item["company_filter"]), (cta_label,item["cta_label"]),
                                  (cta_url,item["cta_url"]), (scheduled,item["scheduled_utc"])):
                replace_entry(widget,value)
            campaign_body.delete("1.0","end")
            campaign_body.insert("1.0",item["body"])
            preview_audience()
        except Exception as exc:
            messagebox.showerror("MailHunt", str(exc), parent=win)

    def update_campaign():
        try:
            cid = selected_campaign()
            if not messagebox.askyesno("MailHunt", "Оновити вибрану кампанію? Початковий список адрес не зміниться.", parent=win):
                return
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                with con:
                    save_details(con,cid,campaign_name.get(),campaign_subject.get(),campaign_body.get("1.0","end-1c"),
                                 cta_label.get(),cta_url.get(),scheduled.get())
            refresh_campaigns()
            selection = next((label for label, value in campaign_ids.items() if value == cid), None)
            if selection:
                campaign_list.set(selection)
            show_campaign()
            messagebox.showinfo("MailHunt","Збережено локально. Запит до Brevo не надіслано.",parent=win)
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)

    def export_preview():
        try:
            cid = selected_campaign()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                html = preview_html(get_campaign(con,cid))
            path = filedialog.asksaveasfilename(parent=win,defaultextension=".html",
                                                filetypes=[("HTML","*.html")],initialfile="mailhunt-preview.html")
            if path:
                Path(path).write_text(html,encoding="utf-8")
                messagebox.showinfo("MailHunt","Локальний HTML-перегляд збережено. Не призначений для розсилки.",parent=win)
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)

    def check_readiness():
        try:
            cid = selected_campaign()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                state = readiness(con,cid)
            lines = [f"Дозволено: {state['eligible']} / {state['total']}",
                     "Заплановано UTC: " + (state["scheduled_utc"] or "не задано"),
                     "Час настав: " + ("так" if state["due"] else "ні")]
            lines.extend(state["blockers"])
            messagebox.showinfo("MailHunt", "\n".join(lines),parent=win)
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)

    for label, callback in (("Відкрити план у редакторі",open_campaign),
                            ("Зберегти зміни та розклад",update_campaign),
                            ("Експортувати HTML-перегляд",export_preview),
                            ("Перевірити готовність",check_readiness)):
        ctk.CTkButton(panel,text=label,command=callback).pack(anchor="w",pady=5)

    ctk.CTkLabel(panel,text="Контроль черги · симуляція",font=("Segoe UI",18,"bold")).pack(anchor="w",pady=(15,2))
    sync_results = queue.Queue()
    queue_info = ctk.CTkLabel(panel,text="Чергу не сформовано",wraplength=700)
    queue_info.pack(anchor="w")

    def dry_run():
        try:
            cid = selected_campaign()
            with closing(connect_db()) as con:
                init_schema(con)
                init_campaigns(con)
                init_queue(con)
                with con:
                    counts = prepare_queue(con,cid)
            queue_info.configure(text=f"Симуляція: підготовлено {counts['prepared']} | виключено {counts['excluded']}. Надіслано 0.")
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)

    def sync_blocks():
        if not messagebox.askyesno("MailHunt","Зчитати стоп-листи Brevo та додати збіги до локального стоп-листа? Відписки не скасовуються.",parent=win):
            return
        sync_btn.configure(state="disabled")

        def work():
            try:
                with closing(connect_db()) as con:
                    encrypted = read_setting(con,SETTING,"")
                if not encrypted:
                    raise ValueError("Спочатку збережіть API-ключ Brevo.")
                with closing(BrevoClient(unseal_key(encrypted))) as api:
                    snapshot = api.suppression_snapshot()
                with closing(connect_db()) as con:
                    init_schema(con)
                    init_queue(con)
                    with con:
                        count = merge_suppression(con,snapshot)
                sync_results.put(("ok",count))
            except Exception:
                sync_results.put(("error","Стоп-лист не синхронізовано. Перевірте API-ключ та доступ Brevo."))

        def poll():
            try:
                kind,data = sync_results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            sync_btn.configure(state="normal")
            if kind == "error":
                messagebox.showerror("MailHunt",data,parent=win)
            else:
                preview_audience()
                show_campaign()
                queue_info.configure(text="Стоп-лист оновлено. Повторіть симуляцію черги.")
                messagebox.showinfo("MailHunt",f"Нових блокувань локальних адрес: {data}",parent=win)

        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)

    sync_btn = ctk.CTkButton(panel,text="Синхронізувати стоп-лист Brevo",command=sync_blocks)
    sync_btn.pack(anchor="w",pady=5)
    ctk.CTkButton(panel,text="Симуляція черги кампанії",command=dry_run).pack(anchor="w",pady=5)

    stats=panes["Статистика"]
    ctk.CTkLabel(stats,text="Статистика кампаній Brevo",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=8)
    stats_list=ctk.CTkOptionMenu(stats,values=["Кампаній ще немає"])
    stats_list.pack(fill="x",pady=6)
    def refresh_stats():
        labels=list(campaign_ids) or ["Кампаній ще немає"]
        old=stats_list.get()
        stats_list.configure(values=labels)
        stats_list.set(old if old in labels else labels[0])
    def selected_stats_campaign():
        cid=campaign_ids.get(stats_list.get())
        if cid is None:
            raise ValueError("Виберіть кампанію у списку")
        return cid
    ctk.CTkButton(stats,text="Оновити список кампаній",command=refresh_stats).pack(anchor="w",pady=5)
    def refresh_active_tab():
        callbacks={"Статистика":refresh_stats,"Підписки":refresh_feedback,"У роботі":refresh_workflow}
        callback=callbacks.get(tabs.get())
        if callback: callback()
    tabs.configure(command=refresh_active_tab)

    from .mailhunt_marketing_ui import build_marketing_export
    build_marketing_export(win, panel, selected_campaign, panes["Статистика"], selected_stats_campaign)

    refresh_campaigns()
    refresh_stats()

    refresh()
    preview_audience()
