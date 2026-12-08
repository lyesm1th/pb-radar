"""Native MailHunt designer: palette, editable blocks and in-app rendered preview."""
import io
import tkinter as tk
from tkinter import filedialog, messagebox, colorchooser, simpledialog
from contextlib import closing
from PIL import Image
import customtkinter as ui
from . import mailhunt_theme as ctk
from .core import connect_db
from .mailhunt_blocks import FONTS, encode_blocks, decode_blocks, check_images, default_brand_blocks
from .mailhunt_attachments import read_logo, read_files, save_files, from_path, inline_image, validate
from .mailhunt_templates import init_templates, templates, save_template
from .mailhunt_html_editor import preview_html

LABELS={"hero":"Банер / заголовок","heading":"Заголовок","text":"Текст","button":"Кнопка","image":"Зображення","features":"Переваги","divider":"Розділювач","space":"Відступ","contacts":"Контакти та соцмережі"}

def starter():
    # No campaign-specific claims or filler in the fixed brand frame.
    return default_brand_blocks()[:1]+[{"type":"text","text":"","size":16,"color":"#252a32"}]+default_brand_blocks()[1:]

def build_designer(win,panel,on_queue):
    from tkinterweb import HtmlFrame
    blocks=starter()
    files=[]
    selected=[1]
    loading=[False]
    pending=[None]
    mobile=[False]
    dirty=[False]
    template_rows={}
    logo=[None]
    panel.grid_columnconfigure(1,weight=1)
    panel.grid_rowconfigure(0,weight=1)
    left=ctk.CTkScrollableFrame(panel,width=210)
    left.grid(row=0,column=0,sticky="nsew",padx=(0,5))
    center=ctk.CTkFrame(panel,fg_color="#172437")
    center.grid(row=0,column=1,sticky="nsew",padx=4)
    center.grid_columnconfigure(0,weight=1)
    center.grid_rowconfigure(1,weight=1)
    right=ctk.CTkScrollableFrame(panel,width=220)
    right.grid(row=0,column=2,sticky="nsew",padx=(5,0))
    bottom=ctk.CTkFrame(panel)
    bottom.grid(row=1,column=0,columnspan=3,sticky="ew",pady=(8,0))
    ctk.CTkLabel(left,text="Шаблон листа",font=(ctk.FONT,15,"bold")).pack(anchor="w",pady=5)
    menu=ctk.CTkOptionMenu(left,values=["Фірмовий шаблон"],width=195)
    menu.pack(fill="x",pady=5)
    ctk.CTkLabel(left,text="Шапка, зміст і футер редагуються",wraplength=190,text_color=ctk.MUTED).pack(anchor="w",pady=4)
    ctk.CTkLabel(left,text="Блоки",font=(ctk.FONT,15,"bold")).pack(anchor="w",pady=(12,5))
    palette=ctk.CTkFrame(left,fg_color="transparent")
    palette.pack(fill="x")
    ctk.CTkLabel(left,text="Структура листа",font=(ctk.FONT,15,"bold")).pack(anchor="w",pady=(12,5))
    structure=tk.Listbox(left,height=8,bg="#0d1727",fg="#e5e7eb",selectbackground="#b62938",highlightthickness=0,borderwidth=0,exportselection=False)
    structure.pack(fill="x",pady=5)
    moves=ctk.CTkFrame(left,fg_color="transparent")
    moves.pack(fill="x")
    toolbar=ctk.CTkFrame(center,fg_color="transparent")
    toolbar.grid(row=0,column=0,sticky="ew",padx=6,pady=6)
    viewport=ctk.CTkFrame(center,fg_color="#e6e8ec",corner_radius=8)
    viewport.grid(row=1,column=0,sticky="nsew",padx=6,pady=(0,6))
    paper=tk.Frame(viewport,bg="#ffffff")
    paper.configure(width=640);paper.pack(fill="y",expand=True,padx=8,pady=8);paper.pack_propagate(False)
    def resize_paper(event):
        paper.configure(width=min(375 if mobile[0] else 640,max(100,event.width-20)))
    viewport.bind("<Configure>",resize_paper,add="+")
    html=HtmlFrame(paper,messages_enabled=False, javascript_enabled=False, on_link_click=lambda url:preview_link(url))
    html.pack(fill="both",expand=True)
    status=ctk.CTkLabel(center,text="",text_color=ctk.MUTED)
    status.grid(row=2,column=0,sticky="ew",padx=8)
    ctk.CTkLabel(right,text="Стилі елемента",font=(ctk.FONT,15,"bold")).pack(anchor="w",pady=5)
    kind=ctk.CTkLabel(right,text="")
    kind.pack(anchor="w")
    section=ctk.CTkOptionMenu(right,values=["Шапка","Зміст","Футер"],command=lambda _:change())
    section.pack(fill="x",pady=4)
    sections={"Шапка":"header","Зміст":"body","Футер":"footer"}
    editor=ctk.CTkTextbox(right,height=140,wrap="word")
    editor.pack(fill="x",pady=5)
    url=ctk.CTkEntry(right,placeholder_text="https://…")
    url.pack(fill="x",pady=5)
    font=ctk.CTkOptionMenu(toolbar,values=list(FONTS),width=120,command=lambda _:change())
    font.pack(side="left",padx=3)
    size=ctk.CTkOptionMenu(toolbar,values=[str(x) for x in range(10,65)],width=55,command=lambda _:change())
    size.pack(side="left",padx=3)
    toggles={}
    for key,label in (("bold","B"),("italic","I"),("underline","U")):
        b=ctk.CTkButton(toolbar,text=label,width=30,command=lambda k=key:toggle(k))
        b.pack(side="left",padx=2); toggles[key]=b
    align=ctk.CTkOptionMenu(toolbar,values=["left","center","right"],width=80,command=lambda _:change())
    align.pack(side="left",padx=3)
    ctk.CTkLabel(right,text="Ширина фото (%)").pack(anchor="w")
    image_width=ctk.CTkOptionMenu(right,values=["20","40","60","80","100"],command=lambda _:change());image_width.pack(fill="x",pady=3)
    ctk.CTkLabel(right,text="Міжрядковий інтервал").pack(anchor="w")
    line_height=ctk.CTkOptionMenu(right,values=["1.0","1.2","1.5","1.8","2.0","2.5"],command=lambda _:change());line_height.pack(fill="x",pady=3)
    ctk.CTkLabel(right,text="Інтервал між літерами").pack(anchor="w")
    spacing=ctk.CTkOptionMenu(right,values=["0","1","2","3","4","5"],command=lambda _:change());spacing.pack(fill="x",pady=3)
    colors={}
    for key,label in (("color","Колір тексту / кнопки"),("background","Колір фону")):
        ctk.CTkLabel(right,text=label).pack(anchor="w",pady=(6,0))
        e=ctk.CTkButton(right,text="#ffffff",command=lambda k=key:choose_color(k))
        e.pack(fill="x",pady=3);colors[key]=e
    ctk.CTkButton(right,text="Редагувати контакти",command=lambda:edit_contacts()).pack(fill="x",pady=5)
    ctk.CTkButton(right,text="Змінити фото",command=lambda:replace_photo()).pack(fill="x",pady=5)
    ctk.CTkButton(right,text="Додати вкладення",command=lambda:add_attachment()).pack(fill="x",pady=5)
    file_status=ctk.CTkLabel(right,text="")
    file_status.pack(anchor="w")
    ctk.CTkLabel(bottom,text="Тема листа:").pack(side="left",padx=8)
    subject=ctk.CTkEntry(bottom)
    subject.pack(side="left",fill="x",expand=True,padx=5,pady=8)
    subject.insert(0,"")
    subject.bind("<KeyRelease>",lambda _:dirty.__setitem__(0,True))
    def current():return blocks[selected[0]]
    def update_list():
        structure.delete(0,"end")
        for b in blocks: structure.insert("end",next(k for k,v in sections.items() if v==b.get("section","body"))+" / "+LABELS[b["type"]]+" · "+b.get("text","")[:22].replace("\n"," "))
        if blocks:
            structure.selection_set(selected[0]);structure.see(selected[0])
        file_status.configure(text=f"Файлів: {len(files)}")
    def load_controls():
        if not blocks:return
        loading[0]=True
        b=current()
        kind.configure(text=LABELS[b["type"]])
        section.set(next(k for k,v in sections.items() if v==b.get("section","body")))
        editor.delete("1.0","end");editor.insert("1.0",b.get("text",""))
        url.delete(0,"end");url.insert(0,b.get("url",""))
        font.set(b.get("font","Arial"));size.set(str(b.get("size",28 if b["type"]=="heading" else 15)))
        align.set(b.get("align","center" if b["type"]=="image" else "left"))
        image_width.set(str(b.get("width",100)));line_height.set(str(b.get("line_height",1.5)));spacing.set(str(b.get("spacing",0)))
        for k,w in toggles.items():w.configure(fg_color="#b62938" if b.get(k,k in ("bold",) and b["type"] in ("hero","heading","button")) else "#24528a")
        for k,w in colors.items():w.configure(text=b.get(k,"#222222" if k=="color" else "#ffffff"))
        loading[0]=False
        update_list()
    def preview_link(url):
        from urllib.parse import urlsplit
        from tkinter import messagebox
        import webbrowser
        if urlsplit(url).scheme in ("http","https","tel","mailto") and "example.invalid" not in url:
            if messagebox.askyesno("MailHunt",f"Відкрити посилання?\n{url}",parent=win): webbrowser.open(url)
    def render():
        pending[0]=None
        try:
            preview_blocks=list(blocks)
            if not any((b.get("text","").strip() or b["type"]=="image") and b.get("section","body")=="body" for b in blocks):
                preview_blocks.append({"type":"space","height":48})
                preview_blocks.append({"type":"text","text":"Тут буде ваш текст","color":"#999999","align":"center","size":16})
            value=encode_blocks(preview_blocks);check_images(value,files)
            html.load_html(preview_html(value,files,logo[0]))
            status.configure(text="Попередній перегляд · остаточний вигляд залежить від поштового клієнта")
        except Exception as exc:status.configure(text=str(exc))
    def schedule():
        if pending[0] is not None:panel.after_cancel(pending[0])
        pending[0]=panel.after(250,render)
    def change(*_):
        if loading[0] or not blocks:return
        b=current()
        b["section"]=sections[section.get()]
        if b["type"]=="image":b.update(width=int(image_width.get()),align=align.get())
        if b["type"] in ("hero","heading","text","button","features"):
            b.update(line_height=float(line_height.get()),spacing=int(spacing.get()))
            b.update(text=editor.get("1.0","end-1c"),font=font.get(),size=int(size.get()),align=align.get())
            if b["type"]=="button":b["url"]=url.get()
        dirty[0]=True;schedule()
    def toggle(key):
        b=current()
        b[key]=not b.get(key,key=="bold" and b["type"] in ("hero","heading","button"))
        change();load_controls()
    def choose_color(key):
        result=colorchooser.askcolor(color=current().get(key,"#ffffff"),parent=win)[1]
        if result:current()[key]=result;change();load_controls()
    def select(_=None):
        pos=structure.curselection()
        if pos:selected[0]=pos[0];load_controls()
    structure.bind("<<ListboxSelect>>",select)
    editor.bind("<KeyRelease>",change);url.bind("<KeyRelease>",change)
    def add_photo():
        path=filedialog.askopenfilename(parent=win,filetypes=[("Фото","*.png *.jpg *.jpeg *.webp *.bmp")])
        if not path:return None
        item=inline_image(from_path(path));validate(files+[item])
        idx=sum(m.startswith("inline:") for _,m,_ in files)
        files.append(item);return idx
    def replace_photo():
        try:
            if current()["type"]!="image":return add("image")
            path=filedialog.askopenfilename(parent=win,filetypes=[("Фото","*.png *.jpg *.jpeg *.webp *.bmp")])
            if not path:return
            positions=[i for i,f in enumerate(files) if f[1].startswith("inline:")]
            new=list(files);new[positions[current()["index"]]]=inline_image(from_path(path));validate(new);files[:]=new
            dirty[0]=True;update_list();schedule()
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=win)
    def add_attachment():
        try:
            paths=filedialog.askopenfilenames(parent=win)
            new=files+[from_path(p) for p in paths];validate(new);files[:]=new
            dirty[0]=True;update_list()
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=win)
    def edit_contacts():
        from .mailhunt_contacts_footer import KINDS,normalize,defaults
        b=current()
        if b["type"]!="contacts":
            found=next((i for i,x in enumerate(blocks) if x["type"]=="contacts"),None)
            if found is None:
                blocks.append({"type":"contacts","section":"footer","items":defaults()})
                found=len(blocks)-1
                dirty[0]=True
            selected[0]=found;load_controls();b=current()
        dialog=ctk.CTkToplevel(win)
        dialog.title("MailHunt · Контакти та соціальні мережі")
        dialog.geometry("940x500");dialog.transient(win);dialog.grab_set()
        ctk.CTkLabel(dialog,text="Тип · назва · адреса посилання",font=(ctk.FONT,16,"bold")).pack(anchor="w",padx=12,pady=8)
        ctk.CTkLabel(dialog,text="Порожні посилання не відображаються в листі. Телефон: tel:+380..., email: mailto:...").pack(anchor="w",padx=12)
        panel_rows=ctk.CTkScrollableFrame(dialog);panel_rows.pack(fill="both",expand=True,padx=12,pady=8)
        rows=[]
        names={v:k for k,v in KINDS.items()}
        def add_row(item=None):
            if len(rows)>=30:return
            item=item or {"kind":"other","label":"","url":""}
            row=ctk.CTkFrame(panel_rows,fg_color="transparent");row.pack(fill="x",pady=4)
            typ=ctk.CTkOptionMenu(row,values=list(names),width=120);typ.set(KINDS[item["kind"]]);typ.pack(side="left",padx=3)
            label=ctk.CTkEntry(row,width=155);label.insert(0,item["label"]);label.pack(side="left",padx=3)
            link=ctk.CTkEntry(row);link.insert(0,item["url"]);link.pack(side="left",fill="x",expand=True,padx=3)
            enabled=tk.BooleanVar(value=item.get("enabled",True))
            ui.CTkCheckBox(row,text="",variable=enabled,width=24).pack(side="left",padx=3)
            record=(row,typ,label,link,enabled);rows.append(record)
            def delete():rows.remove(record);row.destroy()
            ctk.CTkButton(row,text="×",width=32,command=delete).pack(side="left",padx=3)
        for item in b.get("items",[]):add_row(item)
        bar=ctk.CTkFrame(dialog,fg_color="transparent");bar.pack(fill="x",padx=12,pady=8)
        def apply_contacts():
            try:
                items=normalize([{"kind":names[t.get()],"label":l.get(),"url":u.get(),"enabled":e.get()} for _,t,l,u,e in rows])
                b["items"]=items;dirty[0]=True;load_controls();schedule();dialog.destroy()
            except ValueError as exc:messagebox.showerror("MailHunt",str(exc),parent=dialog)
        ctk.CTkButton(bar,text="+ Додати контакт",command=add_row).pack(side="left")
        ctk.CTkButton(bar,text="Застосувати",fg_color="#b62938",command=apply_contacts).pack(side="right")
    def add(k):
        if len(blocks)>=100:return
        b={"type":k,"section":current().get("section","body")}
        try:
            if k=="image":
                idx=add_photo()
                if idx is None:return
                b["index"]=idx
            elif k=="contacts":
                from .mailhunt_contacts_footer import defaults
                b["items"]=defaults();b["section"]="footer"
            elif k=="space":b["height"]=24
            elif k!="divider":
                b.update(text=LABELS[k],color="#b62938" if k=="button" else "#ffffff" if k=="hero" else "#222222")
                if k=="button":b["url"]="https://wisniowski.pl.ua/"
            blocks.insert(selected[0]+1,b);selected[0]+=1;dirty[0]=True;load_controls();schedule()
            if k=="contacts":edit_contacts()
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=win)
    for k,label in LABELS.items():
        ctk.CTkButton(palette,text="+ "+label,command=lambda k=k:add(k),anchor="w").pack(fill="x",pady=2)
    def move(delta):
        i=selected[0];j=i+delta
        if 0<=j<len(blocks):blocks[i],blocks[j]=blocks[j],blocks[i];selected[0]=j;dirty[0]=True;load_controls();schedule()
    def remove():
        if len(blocks)<=1:return
        b=blocks.pop(selected[0])
        if b["type"]=="image" and not any(x["type"]=="image" and x["index"]==b["index"] for x in blocks):
            positions=[i for i,f in enumerate(files) if f[1].startswith("inline:")]
            if b["index"]<len(positions):files.pop(positions[b["index"]])
            for x in blocks:
                if x["type"]=="image" and x["index"]>b["index"]:x["index"]-=1
        selected[0]=min(selected[0],len(blocks)-1);dirty[0]=True;load_controls();schedule()
    for label,cmd in (("↑",lambda:move(-1)),("↓",lambda:move(1)),("×",remove)):
        ctk.CTkButton(moves,text=label,width=40,command=cmd).pack(side="left",padx=2)
    def set_mobile(value):
        mobile[0]=value
        paper.pack_forget()
        if value:
            paper.configure(width=375);paper.pack(fill="y",expand=True,padx=8,pady=8);paper.pack_propagate(False)
        else:
            paper.configure(width=640);paper.pack(fill="y",expand=True,padx=8,pady=8);paper.pack_propagate(False)
        paper.configure(width=min(375 if value else 640,max(100,viewport.winfo_width()-20)))
    for label,value in (("Десктоп · 640 px",False),("Телефон · 375 px",True)):
        ctk.CTkButton(right,text=label,command=lambda v=value:set_mobile(v)).pack(fill="x",pady=3)
    def refresh_templates():
        with closing(connect_db()) as con:
            with con:init_templates(con)
            template_rows.clear();template_rows.update({r["name"]:r for r in templates(con)})
            logo[0]=read_logo(con)
        menu.configure(values=["Фірмовий шаблон"]+list(template_rows))
        schedule()
    def load(value,force=False):
        if dirty[0] and not force and not messagebox.askyesno("MailHunt","Замінити незбережений дизайн?",parent=win):return
        row=template_rows.get(value)
        if row:
            blocks[:]=decode_blocks(row["body"]) or [{"type":"text","text":row["body"]}]
            if not any(b.get("section") in ("header","footer") for b in blocks):
                blocks[:]=default_brand_blocks()[:1]+blocks+default_brand_blocks()[1:]
            with closing(connect_db()) as con:files[:]=read_files(con,"template",row["id"])
            subject.delete(0,"end");subject.insert(0,row["subject"])
        else:
            blocks[:]=starter();files.clear();subject.delete(0,"end");subject.insert(0,"")
        selected[0]=next((i for i,b in enumerate(blocks) if b.get("section","body")=="body"),0);dirty[0]=False;menu.set(value);load_controls();schedule()
    menu.configure(command=load)
    def snapshot():
        title=subject.get().strip()
        if not title:raise ValueError("Вкажіть тему листа")
        body=encode_blocks(blocks);check_images(body,files);validate(files)
        return title,body,list(files)
    def save():
        name=simpledialog.askstring("MailHunt","Назва шаблону",parent=win)
        if not name:return
        try:
            title,body,items=snapshot()
            with closing(connect_db()) as con,con:
                init_templates(con);key=save_template(con,None,name,title,body);save_files(con,"template",key,items)
            dirty[0]=False;refresh_templates();menu.set(name.strip())
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=win)
    def apply():
        try:
            title,body,items=snapshot()
            on_queue(title,body,items)
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=win)
    def reset_brand():
        blocks[:]=default_brand_blocks()[:1]+[b for b in blocks if b.get("section","body")=="body"]+default_brand_blocks()[1:]
        selected[0]=next((i for i,b in enumerate(blocks) if b.get("section","body")=="body"),0)
        dirty[0]=True;load_controls();schedule()
    ctk.CTkButton(left,text="Відновити фірмовий стиль",command=reset_brand).pack(fill="x",pady=4)
    ctk.CTkButton(left,text="Новий лист",command=lambda:load("Фірмовий шаблон")).pack(fill="x",pady=4)
    ctk.CTkButton(left,text="Зберегти як шаблон",command=save).pack(fill="x",pady=4)
    ctk.CTkButton(bottom,text="Попередній перегляд",command=render).pack(side="left",padx=4)
    ctk.CTkButton(bottom,text="До черги",fg_color="#b62938",command=apply).pack(side="right",padx=8)
    refresh_templates();load("Фірмовий шаблон",True)
    return refresh_templates
