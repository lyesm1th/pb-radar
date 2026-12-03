"""CRM reconciliation for the selected business contact, with no CRM writes."""
from contextlib import closing
import queue
import threading
from tkinter import messagebox
from . import mailhunt_theme as ctk
from .core import connect_db,read_setting
from .bitrix_sync import Bitrix,unseal
from .mailhunt_crm_identity import init_identity,lookup_identity,save_identity,identity_rows,identity_status


def build_identity(win,panel,get_email,get_phone):
    frame=ctk.CTkFrame(panel,fg_color=ctk.PANEL_RAISED)
    frame.pack(fill="x",pady=10)
    ctk.CTkLabel(frame,text="Звірка з Bitrix24",font=(ctk.FONT,18,"bold")).pack(anchor="w",padx=12,pady=8)
    ctk.CTkLabel(frame,text="Перевіряє email та телефон серед доступних лідів, контактів і компаній. Не створює ліди та не надає згоду на розсилку.",wraplength=680).pack(anchor="w",padx=12)
    status=ctk.CTkLabel(frame,text="Не перевірено",wraplength=680)
    status.pack(anchor="w",padx=12,pady=6)
    filter_menu=ctk.CTkOptionMenu(frame,values=["Усі","Є збіг email","Є збіг телефону","Без збігів"])
    filter_menu.pack(anchor="w",padx=12,pady=6)
    history=ctk.CTkTextbox(frame,height=140)
    history.pack(fill="x",padx=12,pady=6)
    def refresh(*_):
        with closing(connect_db()) as con:
            with con:
                init_identity(con)
                rows=identity_rows(con)
        choice=filter_menu.get()
        lines=[]
        for row in rows:
            em=any(row["email_matches"].values())
            ph=any(row["phone_matches"].values())
            if choice=="Є збіг email" and not em or choice=="Є збіг телефону" and not ph or choice=="Без збігів" and (em or ph):
                continue
            lines.append(f'{row["email"]} | {row["phone"] or "—"} | {row["status"]} | {row["checked_at"]}')
        history.configure(state="normal")
        history.delete("1.0","end")
        history.insert("1.0","\n".join(lines[:200]) or "Немає перевірених записів")
        history.configure(state="disabled")
    filter_menu.configure(command=refresh)
    results=queue.Queue()
    def check():
        email,phone=get_email(),get_phone()
        if not email.strip():
            messagebox.showinfo("MailHunt","Вкажіть email компанії",parent=win)
            return
        button.configure(state="disabled")
        status.configure(text="Перевірка доступних записів…")
        def work():
            api=None
            try:
                with closing(connect_db()) as con:
                    encrypted=read_setting(con,"bitrix_webhook_dpapi","")
                if not encrypted:
                    results.put(("error","Спочатку підключіть вебхук Bitrix24 у LeadHunt"))
                    return
                api=Bitrix(unseal(encrypted))
                row=lookup_identity(api,email,phone)
                with closing(connect_db()) as con:
                    with con:
                        init_identity(con)
                        save_identity(con,row)
                results.put(("ok",row))
            except Exception:
                results.put(("error","Звірка не підтверджена. Перевірте права CRM, телефон і email. Відсутність доступу не означає новий контакт."))
            finally:
                if api is not None:
                    api.session.close()
        def poll():
            try:
                kind,row=results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            button.configure(state="normal")
            if kind=="error":
                status.configure(text=row)
                return
            label=identity_status(row["email_matches"],row["phone_matches"],row["phone"])
            lines=[label]
            for key,title in (("email_matches","Email"),("phone_matches","Телефон")):
                for entity,ids in row[key].items():
                    if ids:
                        lines.append(title+" "+entity+": "+", ".join(map(str,ids)))
            status.configure(text="\n".join(lines))
            refresh()
        threading.Thread(target=work,daemon=True).start()
        win.after(150,poll)
    button=ctk.CTkButton(frame,text="Звірити email і телефон з CRM",command=check)
    button.pack(anchor="w",padx=12,pady=6)
    refresh()
