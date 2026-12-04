"""Local delivery log. Gmail acceptance is not proof of delivery."""
from contextlib import closing
from tkinter import ttk
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt import init_schema
from .mailhunt_gmail import init_individual_log

def build_history(win,panel):
    ctk.CTkLabel(panel,text="Історія відправлень",font=(ctk.FONT,20,"bold")).pack(anchor="w",pady=5)
    state=ctk.CTkLabel(panel,text="")
    state.pack(anchor="w")
    frame=ctk.CTkFrame(panel)
    frame.pack(fill="x",pady=5)
    tree=ttk.Treeview(frame,columns=("recipient","subject","time","status"),show="headings",height=10)
    for col,label,width in zip(("recipient","subject","time","status"),("Email","Тема","Дата","Результат"),(210,230,165,160)):
        tree.heading(col,text=label);tree.column(col,width=width)
    ys=ttk.Scrollbar(frame,orient="vertical",command=tree.yview)
    tree.configure(yscrollcommand=ys.set)
    ys.pack(side="right",fill="y");tree.pack(side="left",fill="x",expand=True)
    def refresh():
        with closing(connect_db()) as con:
            init_schema(con);init_individual_log(con)
            rows=con.execute("""SELECT g.recipient,d.subject,g.created_at,g.status
                FROM mh_gmail_individual g LEFT JOIN mh_drafts d ON d.id=g.draft_id
                ORDER BY g.created_at DESC,g.draft_id DESC LIMIT 1000""").fetchall()
        labels={"accepted":"Gmail прийняв","unknown":"Невизначено","pending":"Не підтверджено"}
        tree.delete(*tree.get_children())
        for r in rows:
            tree.insert("","end",values=(r[0],r[1] or "",r[2],labels.get(r[3],r[3])))
        state.configure(text=f"Останніх записів: {len(rows)}")
    ctk.CTkButton(panel,text="Оновити історію",command=refresh).pack(anchor="w",pady=4)
    refresh()
    return refresh
