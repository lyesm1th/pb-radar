"""Native visual editor; preview approximates the shared email HTML renderer."""
import io
from tkinter import filedialog,messagebox
from PIL import Image
from . import mailhunt_theme as ctk
from .mailhunt_design import encode,decode,color,safe_url,render
from .mailhunt_attachments import is_inline,inline_image,from_path,validate

def open_design(win,body,files,logo,on_apply):
    dialog=ctk.CTkToplevel(win)
    dialog.title("MailHunt · Візуальний редактор")
    dialog.geometry("1200x760")
    dialog.transient(win)
    dialog.grab_set()
    design=decode(body) or {"color":"#bd1926","blocks":[{"kind":"text","text":body}] if body else []}
    blocks=[dict(b) for b in design["blocks"]]
    assets=list(files)
    top=ctk.CTkFrame(dialog)
    top.pack(fill="x",padx=12,pady=8)
    accent=ctk.CTkEntry(top,width=100)
    accent.insert(0,design["color"])
    accent.pack(side="left",padx=5)
    ctk.CTkLabel(top,text="Колір бренду HEX").pack(side="left")
    width=[640]
    left=ctk.CTkScrollableFrame(dialog,width=400)
    left.pack(side="left",fill="both",expand=True,padx=8,pady=8)
    right=ctk.CTkScrollableFrame(dialog,fg_color="#f2f3f5",width=660)
    right.pack(side="right",fill="both",expand=True,padx=8,pady=8)
    refs=[]
    def preview(*_):
        for child in right.winfo_children():child.destroy()
        refs.clear()
        w=width[0]
        c=color(accent.get())
        paper=ctk.CTkFrame(right,fg_color="#ffffff",width=w,corner_radius=0)
        paper.pack(pady=8)
        ctk.CTkFrame(paper,height=5,fg_color=c,corner_radius=0).pack(fill="x")
        inline=[f for f in assets if is_inline(f[1])]
        used=set()
        def picture(data,maxw,maxh=1000):
            try:
                with Image.open(io.BytesIO(data)) as source:
                    im=source.copy()
                im.thumbnail((maxw,maxh))
                photo=ctk.CTkImage(light_image=im,dark_image=im,size=im.size)
                refs.append(photo)
                ctk.CTkLabel(paper,text="",image=photo).pack(padx=24,pady=12)
            except Exception:pass
        for b in blocks:
            kind=b.get("kind")
            text=b.get("text","")
            align=b.get("align","left")
            anchor={"left":"w","center":"center","right":"e"}.get(align,"w")
            if kind=="image":
                i=b.get("index",-1)
                if 0<=i<len(inline):
                    picture(inline[i][2],w-48);used.add(i)
            elif kind=="divider":
                ctk.CTkFrame(paper,height=1,fg_color="#dddddd").pack(fill="x",padx=24,pady=12)
            elif kind=="button":
                ctk.CTkLabel(paper,text=text,fg_color=c,text_color="white",corner_radius=5,padx=22,pady=12,wraplength=w-70).pack(anchor=anchor,padx=24,pady=12)
            else:
                ctk.CTkLabel(paper,text=text,text_color=c if kind=="heading" else "#222222",font=("Arial",26 if kind=="heading" else 16,"bold" if kind=="heading" else "normal"),wraplength=w-48,justify=align,anchor=anchor).pack(fill="x",padx=24,pady=12)
        for i,f in enumerate(inline):
            if i not in used:picture(f[2],w-48)
        if logo:picture(logo[2],180,85)
        ctk.CTkLabel(paper,text="Відписатись від маркетингових повідомлень",text_color="#777777",font=("Arial",12),wraplength=w-30).pack(pady=20,padx=12)
        ctk.CTkLabel(right,text="Макет · поштові клієнти можуть відображати його дещо інакше",text_color="#555555",wraplength=w).pack(pady=5)
    def resize(value):
        width[0]=640 if value=="ПК" else 360
        preview()
    ctk.CTkOptionMenu(top,values=["ПК","Смартфон"],command=resize,width=120).pack(side="right",padx=4)
    accent.bind("<KeyRelease>",preview)
    def update(i,key,value):
        blocks[i][key]=value
        preview()
    def move(i,d):
        j=i+d
        if 0<=j<len(blocks):
            blocks[i],blocks[j]=blocks[j],blocks[i]
            rebuild()
    def remove(i):
        old=blocks.pop(i)
        if old.get("kind")=="image":
            index=old["index"]
            if not any(b.get("kind")=="image" and b.get("index")==index for b in blocks):
                positions=[j for j,f in enumerate(assets) if is_inline(f[1])]
                if 0<=index<len(positions): assets.pop(positions[index])
                for b in blocks:
                    if b.get("kind")=="image" and b["index"]>index:b["index"]-=1
        rebuild()
    def rebuild():
        for child in left.winfo_children():child.destroy()
        for i,b in enumerate(blocks):
            row=ctk.CTkFrame(left)
            row.pack(fill="x",pady=5)
            bar=ctk.CTkFrame(row,fg_color="transparent")
            bar.pack(fill="x",padx=4,pady=4)
            ctk.CTkLabel(bar,text={"heading":"Заголовок","text":"Текст","button":"Кнопка","divider":"Розділювач","image":"Фото"}.get(b["kind"],b["kind"])).pack(side="left")
            for label,cmd in (("↑",lambda j=i:move(j,-1)),("↓",lambda j=i:move(j,1)),("×",lambda j=i:remove(j))):
                ctk.CTkButton(bar,text=label,width=30,command=cmd).pack(side="right",padx=2)
            if b["kind"]!="divider":
                e=ctk.CTkTextbox(row,height=95 if b["kind"]=="text" else 48)
                e.insert("1.0",b.get("text",""))
                e.pack(fill="x",padx=4,pady=4)
                e.bind("<KeyRelease>",lambda event,j=i,w=e:update(j,"text",w.get("1.0","end-1c")))
                align=ctk.CTkOptionMenu(row,values=["left","center","right"],command=lambda v,j=i:update(j,"align",v))
                align.set(b.get("align","left"));align.pack(anchor="w",padx=4,pady=3)
            if b["kind"] in ("button","image"):
                link=ctk.CTkEntry(row,placeholder_text="https://…")
                link.insert(0,b.get("url",""))
                link.pack(fill="x",padx=4,pady=4)
                link.bind("<KeyRelease>",lambda event,j=i,w=link:update(j,"url",w.get()))
        preview()
    def add(kind):
        block={"kind":kind,"text":{"heading":"Заголовок","text":"Текст","button":"Дізнатись більше"}.get(kind,""),"align":"left"}
        if kind=="image":
            path=filedialog.askopenfilename(parent=dialog,filetypes=[("Фото","*.png *.jpg *.jpeg *.webp *.bmp")])
            if not path:return
            try:
                item=inline_image(from_path(path));validate(assets+[item])
                block["index"]=sum(is_inline(f[1]) for f in assets)
                block["text"]=item[0]
                assets.append(item)
            except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=dialog);return
        blocks.append(block);rebuild()
    for title,kind in (("+ Заголовок","heading"),("+ Текст","text"),("+ Фото","image"),("+ Кнопка","button"),("+ Лінія","divider")):
        ctk.CTkButton(top,text=title,width=90,command=lambda k=kind:add(k)).pack(side="left",padx=2)
    def apply():
        try:
            for b in blocks:
                if b.get("kind")=="button" and not safe_url(b.get("url","")):raise ValueError("Вкажіть URL для кнопки")
            # Existing inline files not explicitly positioned are preserved.
            text=encode(blocks,color(accent.get()))
            render(text,"https://example.invalid",sum(is_inline(f[1]) for f in assets),bool(logo))
            on_apply(text,assets)
            dialog.destroy()
        except Exception as exc:messagebox.showerror("MailHunt",str(exc),parent=dialog)
    ctk.CTkButton(top,text="Застосувати",command=apply,width=110).pack(side="right",padx=4)
    rebuild()
