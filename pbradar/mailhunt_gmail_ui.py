"""Gmail provider setup. All secrets stay on the local Windows profile."""
from contextlib import closing
import queue
import threading
from tkinter import filedialog,messagebox

from . import mailhunt_theme as ctk
from .core import connect_db,read_setting,write_setting
from .mailhunt_gmail import (SETTING,authorize,seal_credentials,restore_credentials,
                             account_email,init_gmail_log,send_self_test,GmailSetupError,setup_error)


def build_gmail_settings(win,panel):
    frame=ctk.CTkFrame(panel,fg_color=ctk.PANEL_RAISED)
    frame.pack(fill="x",pady=12)
    ctk.CTkLabel(frame,text="Gmail · OAuth 2.0",font=(ctk.FONT,18,"bold")).pack(anchor="w",padx=12,pady=8)
    ctk.CTkLabel(frame,text="Надсилання та необов’язковий доступ до заголовків відповідей. Тест — тільки на власну адресу.",wraplength=700).pack(anchor="w",padx=12)
    email=ctk.CTkEntry(frame,placeholder_text="Погоджена адреса Gmail")
    email.pack(fill="x",padx=12,pady=6)
    status=ctk.CTkLabel(frame,text="Не підключено",wraplength=700)
    status.pack(anchor="w",padx=12,pady=6)
    with closing(connect_db()) as con:
        if read_setting(con,SETTING,""):
            status.configure(text="Захищені дані Gmail збережено; перевірте підключення")
    results=queue.Queue()
    buttons=[]

    def start(work,stage):
        for b in buttons:
            b.configure(state="disabled")
        def worker():
            try:
                results.put(("ok",work()))
            except Exception as exc:
                results.put(("error",setup_error(stage,exc) + (" Перевірте Надіслані Gmail; не повторюйте автоматично." if stage=="Тестове відправлення" else "")))
        def poll():
            try:
                kind,msg=results.get_nowait()
            except queue.Empty:
                win.after(150,poll)
                return
            for b in buttons:
                b.configure(state="normal")
            status.configure(text=msg)
            if kind=="error":
                messagebox.showerror("MailHunt",msg,parent=win)
        threading.Thread(target=worker,daemon=True).start()
        win.after(150,poll)

    def connect(read_replies=False):
        expected=email.get().strip()
        if not expected:
            messagebox.showinfo("MailHunt","Вкажіть адресу Gmail",parent=win)
            return
        if read_replies and not messagebox.askyesno("MailHunt","Дозволити читання заголовків відповідей у раніше надісланих через MailHunt листуваннях? Тіла листів не читаються.",parent=win): return
        path=filedialog.askopenfilename(parent=win,filetypes=[("Google OAuth JSON","*.json")])
        if not path:
            return
        if not messagebox.askyesno("MailHunt","Відкрити Google для авторизації та зберегти токен локально через Windows DPAPI?",parent=win):
            return
        def work():
            creds,account=authorize(path,expected,read_replies=read_replies)
            try:
                encrypted=seal_credentials(creds,account)
            except Exception as exc:
                raise GmailSetupError(setup_error("Збереження Windows DPAPI",exc)) from None
            with closing(connect_db()) as con:
                with con:
                    write_setting(con,SETTING,encrypted)
            return "Підключено Gmail: "+account
        start(work,"Підключення Gmail")

    def stored():
        with closing(connect_db()) as con:
            data=read_setting(con,SETTING,"")
        if not data:
            raise GmailSetupError("Локального токена немає. Спочатку підключіть Gmail (OAuth JSON).")
        return restore_credentials(data)

    def check():
        def work():
            creds,expected=stored()
            if account_email(creds).casefold()!=expected.casefold():
                raise ValueError("Акаунт змінився")
            return "Gmail авторизовано: "+expected
        start(work,"Перевірка Gmail")

    def test():
        if not messagebox.askyesno("MailHunt","Надіслати один нерекламний лист з підключеної скриньки на неї саму?",parent=win):
            return
        def work():
            creds,expected=stored()
            with closing(connect_db()) as con:
                init_gmail_log(con)
                mid=send_self_test(con,creds,expected)
            return "Google прийняв тест: "+mid+". Перевірте скриньку."
        start(work,"Тестове відправлення")

    def forget():
        if messagebox.askyesno("MailHunt","Видалити локальний токен? Для відкликання дозволу також скористайтеся налаштуваннями Google.",parent=win):
            with closing(connect_db()) as con:
                with con:
                    write_setting(con,SETTING,"")
            status.configure(text="Не підключено")

    for label,callback in (("Підключити Gmail (OAuth JSON)",connect),("Підключити Gmail + відповіді",lambda:connect(True)),("Перевірити Gmail",check),
                           ("Тест на власну скриньку",test),("Видалити локальний токен Gmail",forget)):
        b=ctk.CTkButton(frame,text=label,command=callback)
        b.pack(anchor="w",padx=12,pady=5)
        buttons.append(b)
    return test


def build_gmail_draft_send(win,panel,get_draft_id):
    from .mailhunt import init_schema
    from .mailhunt_gmail import init_individual_log,send_requested_draft
    results=queue.Queue()
    status=ctk.CTkLabel(panel,text="Gmail: виберіть збережену відповідь на запит клієнта",wraplength=700)
    status.pack(anchor="w",pady=5)

    def send():
        try:
            draft_id=get_draft_id()
            with closing(connect_db()) as con:
                init_schema(con)
                row=con.execute("SELECT email,subject,body FROM mh_drafts WHERE id=?",(draft_id,)).fetchone()
                encrypted=read_setting(con,SETTING,"")
                from .mailhunt_attachments import read_files,describe_files,signature
                files=read_files(con,"draft",draft_id)
                logos=read_files(con,"draft_logo",draft_id)
            if not row or not encrypted:
                raise ValueError("Виберіть чернетку та підключіть Gmail")
            reviewed=tuple(row)
            reviewed_files=signature(files+logos)
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
            return
        # A dedicated read-only review window shows the exact saved text.
        review=ctk.CTkToplevel(win)
        review.title("MailHunt · Перевірка листа Gmail")
        review.geometry("700x550")
        review.transient(win)
        ctk.CTkLabel(review,text="Кому: "+reviewed[0]).pack(anchor="w",padx=16,pady=8)
        ctk.CTkLabel(review,text="Тема: "+reviewed[1],wraplength=640).pack(anchor="w",padx=16)
        preview=ctk.CTkTextbox(review)
        preview.pack(fill="both",expand=True,padx=16,pady=8)
        preview.insert("1.0",reviewed[2]+"\n\n"+describe_files(files,logos[0] if logos else None))
        preview.configure(state="disabled")

        def approve():
            if not messagebox.askyesno("MailHunt","Підтвердьте, що адресат запросив саме цю інформацію. Надіслати один лист?",parent=review):
                return
            review.destroy()
            button.configure(state="disabled")
            def work():
                try:
                    creds,expected=restore_credentials(encrypted)
                    with closing(connect_db()) as con:
                        init_schema(con)
                        init_individual_log(con)
                        mid=send_requested_draft(con,creds,expected,draft_id,reviewed,reviewed_files=reviewed_files)
                    results.put(("ok","Google прийняв лист: "+mid))
                except Exception as exc:
                    results.put(("error","Лист не підтверджено. Перевірте дозвіл, стоп-лист, авторизацію та Надіслані Gmail."))
            def poll():
                try:
                    kind,msg=results.get_nowait()
                except queue.Empty:
                    win.after(150,poll)
                    return
                button.configure(state="normal")
                status.configure(text=msg)
                if kind=="error":
                    messagebox.showerror("MailHunt",msg,parent=win)
            threading.Thread(target=work,daemon=True).start()
            win.after(150,poll)
        ctk.CTkButton(review,text="Підтвердити та надіслати",command=approve,fg_color=ctk.ACCENT).pack(anchor="e",padx=16,pady=12)
        review.grab_set()

    button=ctk.CTkButton(panel,text="Надіслати вибрану чернетку через Gmail",command=send)
    button.pack(anchor="w",pady=5)
