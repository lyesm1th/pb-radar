"""Local delivery log. Gmail acceptance is not proof of delivery."""
from contextlib import closing
from tkinter import ttk,messagebox
import queue
import threading
from .mailhunt_crm_history import init_crm_history,sync_pending
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt import init_schema
from .mailhunt_gmail import init_individual_log
from .mailhunt_templates import init_templates
from .mailhunt_history_reset import init_history_reset,hide_history

def build_history(win,panel):
    ctk.CTkLabel(panel,text="Історія відправлень",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=5)
    state=ctk.CTkLabel(panel,text="")
    state.pack(anchor="w")
    frame=ctk.CTkFrame(panel)
    frame.pack(fill="x",pady=5)
    tree=ttk.Treeview(frame,style="MailHunt.Treeview",columns=("recipient","subject","time","status","crm"),show="headings",height=10)
    for col,label,width in zip(("recipient","subject","time","status"),("Email","Тема","Дата","Результат","Bitrix24"),(180,190,135,130,145)):
        tree.heading(col,text=label);tree.column(col,width=width)
    ys=ctk.CTkScrollbar(frame,orientation="vertical",command=tree.yview)
    tree.configure(yscrollcommand=ys.set)
    ys.pack(side="right",fill="y");tree.pack(side="left",fill="x",expand=True)
    def refresh():
        with closing(connect_db()) as con:
            init_schema(con);init_individual_log(con)
            with con:
                init_crm_history(con); init_templates(con); init_history_reset(con)
            rows=con.execute("""SELECT g.recipient,d.subject,g.created_at,g.status,h.status,g.draft_id
                FROM mh_gmail_individual g LEFT JOIN mh_drafts d ON d.id=g.draft_id
                LEFT JOIN mh_crm_history h ON h.draft_id=g.draft_id
                WHERE NOT EXISTS(SELECT 1 FROM mh_history_hidden x WHERE x.draft_id=g.draft_id)
                ORDER BY g.created_at DESC,g.draft_id DESC LIMIT 1000""").fetchall()
        labels={"accepted":"Gmail прийняв","unknown":"Невизначено","pending":"Не підтверджено"}
        crm_labels={"synced":"Записано","no_lead":"Ліда немає","ambiguous":"Кілька лідів","pending":"Очікує","retry":"Очікує повтору","unknown":"Не підтверджено","writing":"Не підтверджено"}
        tree.delete(*tree.get_children())
        for r in rows:
            tree.insert("","end",iid=str(r[5]),values=(r[0],r[1] or "",r[2],labels.get(r[3],r[3]),crm_labels.get(r[4],r[4] or "—")))
        state.configure(text=f"Останніх записів: {len(rows)}")
    ctk.CTkButton(panel,text="Оновити історію",command=refresh).pack(anchor="w",pady=4)
    def remove_selected():
        ids=tree.selection()
        if not ids:
            messagebox.showinfo("MailHunt","Виберіть записи історії.",parent=win)
            return
        if not messagebox.askyesno("MailHunt","Прибрати вибрані підтверджені записи з історії та дозволити повторний вибір їх шаблонів для адрес із чинною згодою? Стоп-лист і записи CRM залишаться.",parent=win):
            return
        with closing(connect_db()) as con:
            with con:
                count=hide_history(con,ids)
        refresh()
        state.configure(text=f"Прибрано: {count}. Невизначені / непідтверджені відправлення не скидаються.")
    ctk.CTkButton(panel,text="Видалити вибране з історії",command=remove_selected).pack(anchor="w",pady=4)
    def sync():
        button.configure(state="disabled")
        state.configure(text="Синхронізація Bitrix24…")
        results=queue.Queue()
        def worker():
            try:
                with closing(connect_db()) as con:
                    counts=sync_pending(con)
                results.put(", ".join(f"{crm_labels.get(k,k)}: {v}" for k,v in counts.items()) or "Немає нових записів")
            except Exception:
                results.put("Bitrix24 недоступний. Перевірте вебхук.")
        def poll():
            try: msg=results.get_nowait()
            except queue.Empty:
                win.after(250,poll); return
            button.configure(state="normal"); refresh(); state.configure(text=msg)
        threading.Thread(target=worker,daemon=True).start(); win.after(250,poll)
    crm_labels={"synced":"Записано","no_lead":"Ліда немає","ambiguous":"Кілька лідів","retry":"Очікує повтору","unknown":"Не підтверджено","not_configured":"CRM не підключено","portal_changed":"Інший портал"}
    button=ctk.CTkButton(panel,text="Синхронізувати з Bitrix24",command=sync)
    button.pack(anchor="w",pady=4)
    refresh()
    return refresh
