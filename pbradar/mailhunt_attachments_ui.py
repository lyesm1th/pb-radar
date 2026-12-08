from tkinter import filedialog,messagebox
from . import mailhunt_theme as ctk
from .mailhunt_attachments import from_path,validate,inline_image,is_inline

def build_files(win,panel):
    files=[]
    frame=ctk.CTkFrame(panel)
    frame.pack(fill="x",pady=6)
    ctk.CTkLabel(frame,text="Вкладення").pack(anchor="w",padx=8)
    rows=ctk.CTkFrame(frame)
    rows.pack(fill="x",padx=8,pady=4)
    total=ctk.CTkLabel(frame,text="")
    total.pack(anchor="w",padx=8)
    def refresh():
        for child in rows.winfo_children(): child.destroy()
        for i,(name,mime,data) in enumerate(files):
            line=ctk.CTkFrame(rows,fg_color="transparent")
            line.pack(fill="x")
            ctk.CTkLabel(line,text=f"{name} · {len(data)/1_000_000:.2f} МБ",wraplength=550).pack(side="left")
            ctk.CTkButton(line,text="×",width=35,command=lambda j=i:remove(j)).pack(side="right")
            if mime.startswith("image/") or is_inline(mime):
                mode=ctk.CTkOptionMenu(line,values=["Файл","В тілі листа","Обидва"] if not is_inline(mime) else ["В тілі листа","Файл"],width=145,command=lambda value,j=i:change_mode(j,value))
                mode.set("В тілі листа" if is_inline(mime) else "Файл")
                mode.pack(side="right",padx=4)
        total.configure(text=f"{len(files)} файлів · {sum(len(f[2]) for f in files)/1_000_000:.2f} / 25 МБ")
    def change_mode(i,value):
        old=files[i]
        try:
            new=list(files)
            if value=="Файл":
                new[i]=(old[0],old[1].removeprefix("inline:"),old[2])
            elif value=="В тілі листа" and not is_inline(old[1]):
                new[i]=inline_image(old)
            elif value=="Обидва" and not is_inline(old[1]):
                new.insert(i+1,inline_image(old))
            validate(new)
            files[:]=new
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
        refresh()
    def remove(i):
        files.pop(i);refresh()
    def add():
        paths=filedialog.askopenfilenames(parent=win,title="Додати вкладення")
        if not paths:return
        try:
            new=list(files)
            for p in paths:
                new.append(from_path(p));validate(new)
            files[:]=new;refresh()
        except Exception as exc:
            messagebox.showerror("MailHunt",str(exc),parent=win)
    def set_files(value):
        files[:]=value;refresh()
    ctk.CTkButton(frame,text="+ Додати файли",command=add).pack(anchor="w",padx=8,pady=5)
    refresh()
    return lambda:list(files),set_files
