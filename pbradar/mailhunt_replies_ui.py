"""Optional background reply metadata sync while MailHunt is open."""
from contextlib import closing
from tkinter import messagebox
import threading,queue,webbrowser
from . import mailhunt_theme as ctk
from .core import connect_db,read_setting
from .mailhunt_gmail import SETTING,METADATA_SCOPE,restore_credentials,init_individual_log
from .mailhunt_replies import init_replies,sync_replies,reply_rows

def build_replies(win,panel):
    frame=ctk.CTkFrame(panel)
    frame.pack(fill="x",pady=12)
    ctk.CTkLabel(frame,text="Gmail · Отримані відповіді",font=(ctk.FONT,18,"bold")).pack(anchor="w",padx=8,pady=5)
    ctk.CTkLabel(frame,text="Заголовки відповідей до листів MailHunt. Зміст, відмови у тексті та наміри перевіряються менеджером; автоматичних відповідей немає.",wraplength=680).pack(anchor="w",padx=8)
    status=ctk.CTkLabel(frame,text="Очікує перевірки",wraplength=680)
    status.pack(anchor="w",padx=8)
    menu=ctk.CTkOptionMenu(frame,values=["—"])
    menu.pack(fill="x",padx=8,pady=5)
    records={}
    stop=threading.Event()
    running=[False]
    timer=[None]
    results=queue.Queue()
    def schedule(delay):
        if stop.is_set(): return
        if timer[0] is not None: win.after_cancel(timer[0])
        timer[0]=win.after(delay,run)
    def run():
        timer[0]=None
        if running[0] or stop.is_set(): return
        running[0]=True
        def work():
            try:
                with closing(connect_db()) as con:
                    value=read_setting(con,SETTING,"")
                    if not value: raise ValueError()
                    creds,sender=restore_credentials(value)
                    if not creds.has_scopes([METADATA_SCOPE]): raise ValueError()
                    init_individual_log(con)
                    with con: init_replies(con)
                    count=sync_replies(con,creds,sender,stop=stop)
                    data=reply_rows(con,sender)
                results.put(("ok",count,data))
            except Exception:
                results.put(("error",0,[]))
        def poll():
            if stop.is_set(): return
            try: kind,count,data=results.get_nowait()
            except queue.Empty:
                win.after(250,poll);return
            running[0]=False
            if kind=="ok":
                records.clear()
                records.update({f"{i+1}. {r[0]} | {r[1]} | {r[2]}":r[3] for i,r in enumerate(data)})
                menu.configure(values=list(records) or ["—"])
                menu.set(next(iter(records),"—"))
                status.configure(text=f"Відповідей: {len(data)} · нових: {count}")
            else:
                status.configure(text="Відповіді недоступні. Підключіть Gmail + відповіді або перевірте авторизацію.")
            schedule(300000)
        threading.Thread(target=work,daemon=True).start()
        win.after(250,poll)
    def open_thread():
        tid=records.get(menu.get())
        if tid:
            from urllib.parse import quote
            webbrowser.open("https://mail.google.com/mail/u/0/#all/"+quote(tid,safe=""))
    def cleanup(event):
        if event.widget is win:
            stop.set()
            if timer[0] is not None:
                try: win.after_cancel(timer[0])
                except Exception: pass
    win.bind("<Destroy>",cleanup,add="+")
    ctk.CTkButton(frame,text="Перевірити відповіді зараз",command=lambda:schedule(0) if not running[0] else None).pack(anchor="w",padx=8,pady=5)
    ctk.CTkButton(frame,text="Відкрити листування Gmail",command=open_thread).pack(anchor="w",padx=8,pady=5)
    schedule(2000)
