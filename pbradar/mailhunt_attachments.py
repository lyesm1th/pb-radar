"""Local immutable attachment snapshots. No external file hosting."""
import hashlib
import io
import mimetypes
from pathlib import Path

LIMIT=25_000_000
# Leave space for MIME encoding and the Gmail API's encoded request limit.
MIME_LIMIT=35_000_000
BLOCKED={".exe",".com",".bat",".cmd",".scr",".msi",".msp",".js",".jse",".vbs",".vbe",".ps1",".jar",".apk",".dll",".hta",".iso",".lnk",".reg",".cpl",".wsf",".wsh",".ade",".adp",".app",".chm",".lib",".mde",".msc",".mst",".sct",".shb",".sys",".vb",".vxd",".cab",".ins",".isp",".pif"}

def init_files(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_file_blobs (
        hash TEXT PRIMARY KEY, data BLOB NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mh_file_links (
        kind TEXT NOT NULL, owner TEXT NOT NULL, position INTEGER NOT NULL,
        name TEXT NOT NULL, mime TEXT NOT NULL, hash TEXT NOT NULL,
        PRIMARY KEY(kind,owner,position))""")

def read_files(con,kind,owner):
    init_files(con)
    return [(r[0],r[1],bytes(r[2])) for r in con.execute(
        """SELECT l.name,l.mime,b.data FROM mh_file_links l JOIN mh_file_blobs b ON b.hash=l.hash
        WHERE l.kind=? AND l.owner=? ORDER BY l.position""",(kind,str(owner)))]

INLINE_PREFIX="inline:"
def is_inline(mime):
    return mime.startswith(INLINE_PREFIX)

def inline_image(item):
    from PIL import Image,ImageOps
    name,mime,data=item
    with Image.open(io.BytesIO(data)) as source:
        image=ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1200,2400),Image.Resampling.LANCZOS)
        out=io.BytesIO()
        image.save(out,format="JPEG",quality=90,optimize=True)
    return (Path(name).stem+".jpg",INLINE_PREFIX+"image/jpeg",out.getvalue())

def validate(files):
    if sum(len(x[2]) for x in files)>LIMIT:
        raise ValueError("Вкладення понад 25 МБ. Додайте посилання Google Drive у текст листа.")
    for name,mime,data in files:
        if not name or any(c in name for c in "\r\n") or any(x.lower() in BLOCKED for x in Path(name).suffixes):
            raise ValueError("Gmail блокує цей тип вкладення: "+name)
        if is_inline(mime) and mime!=INLINE_PREFIX+"image/jpeg":
            raise ValueError("Некоректне вбудоване зображення")
        if "/" not in mime or not data:
            raise ValueError("Некоректне або порожнє вкладення: "+name)

def from_path(path):
    p=Path(path)
    if p.stat().st_size>LIMIT: raise ValueError("Файл понад 25 МБ. Використайте посилання Google Drive.")
    with p.open("rb") as stream: data=stream.read(LIMIT+1)
    item=(p.name,mimetypes.guess_type(p.name)[0] or "application/octet-stream",data)
    validate([item])
    return item

def save_files(con,kind,owner,files):
    validate(files)
    init_files(con)
    con.execute("DELETE FROM mh_file_links WHERE kind=? AND owner=?",(kind,str(owner)))
    for i,(name,mime,data) in enumerate(files):
        digest=hashlib.sha256(data).hexdigest()
        con.execute("INSERT OR IGNORE INTO mh_file_blobs VALUES(?,?)",(digest,data))
        con.execute("INSERT INTO mh_file_links VALUES(?,?,?,?,?,?)",(kind,str(owner),i,name,mime,digest))

def signature(files):
    return tuple((n,m,hashlib.sha256(d).hexdigest()) for n,m,d in files)

def logo_from_path(path):
    from PIL import Image, ImageOps
    if Path(path).stat().st_size>LIMIT: raise ValueError("Логотип завеликий")
    with Image.open(path) as source:
        image=ImageOps.exif_transpose(source).convert("RGBA")
        if image.getbbox(): image=image.crop(image.getbbox())
        image.thumbnail((540,255),Image.Resampling.LANCZOS)
        out=io.BytesIO()
        image.save(out,format="PNG")
    return ("logo.png","image/png",out.getvalue())

def read_logo(con):
    files=read_files(con,"settings","logo")
    if files: return files[0]
    if con.execute("SELECT 1 FROM mh_file_links WHERE kind='settings' AND owner='logo_disabled'").fetchone(): return None
    default=Path(__file__).resolve().parent/"assets"/"brand-email-original.webp"
    return logo_from_path(default) if default.is_file() else None

def describe_files(files,logo=None):
    return "Вкладення: "+(", ".join(f"{n} ({'в листі' if is_inline(m) else 'файл'}, {len(d)/1_000_000:.2f} МБ)" for n,m,d in files) or "немає")+f"\nЗагалом: {sum(len(d) for n,m,d in files)/1_000_000:.2f} МБ"+("\nЛоготип у підписі" if logo else "")

def attach(message,files,logo=None):
    validate(list(files)+([logo] if logo else []))
    inline=[(n,m,d) for n,m,d in files if is_inline(m)]
    existing=message.get_body(preferencelist=("html",))
    branded=existing is not None and "<!--mailhunt-brand-logo-->" in existing.get_content()
    if logo or inline or branded:
        html=existing
        if html is None:
            from html import escape
            text=message.get_body(preferencelist=("plain",)).get_content()
            message.add_alternative("<html><body>"+escape(text).replace("\n","<br>")+"</body></html>",subtype="html")
            html=message.get_body(preferencelist=("html",))
        content=html.get_content()
        from html import escape
        tag="".join(f'<div style="margin:12px 0"><img src="cid:mailhunt-image-{i}" alt="{escape(n,quote=True)}" style="display:block;width:100%;max-width:720px;height:auto"></div>' for i,(n,m,d) in enumerate(inline) if f'src="cid:mailhunt-image-{i}"' not in content)
        if "<!--mailhunt-brand-images-->" in content:
            content=content.replace("<!--mailhunt-brand-images-->",tag,1)
            tag=""
            if logo:
                content=content.replace("<!--mailhunt-brand-logo-->",'<img src="cid:mailhunt-signature-logo" alt="POLSKI BRAMY" width="180" style="display:block;max-width:100%;height:auto;margin:0">',1)
            else:
                content=content.replace("<!--mailhunt-brand-logo-->",'<strong style="font-size:18px;color:#161d27;line-height:1.1">POLSKI<br>BRAMY</strong>',1)
        elif logo: tag+='<div style="margin-top:8px"><img src="cid:mailhunt-signature-logo" alt="POLSKI BRAMY" style="max-width:180px;max-height:85px;height:auto;width:auto"></div>'
        # Place below signature, before the unsubscribe footer in marketing mail.
        anchor='<div style="margin-top:24px">'
        if tag: content=content.replace(anchor,tag+anchor,1) if anchor in content else content.replace("</body>",tag+"</body>",1)
        html.set_content(content,subtype="html")
        from .mailhunt_contacts_footer import KINDS,icon
        for kind in KINDS:
            if f'src="cid:mailhunt-contact-{kind}"' in content:
                html.add_related(icon(kind),maintype="image",subtype="png",cid=f"<mailhunt-contact-{kind}>",filename=kind+".png",disposition="inline")
        for i,(n,m,d) in enumerate(inline):
            html.add_related(d,maintype="image",subtype="jpeg",cid=f"<mailhunt-image-{i}>",filename=n,disposition="inline")
        if logo: html.add_related(logo[2],maintype="image",subtype="png",cid="<mailhunt-signature-logo>",filename="logo.png",disposition="inline")
    for name,mime,data in files:
        if is_inline(mime): continue
        main,sub=mime.split("/",1)
        message.add_attachment(data,maintype=main,subtype=sub,filename=name)
    raw=message.as_bytes()
    if len(raw)>MIME_LIMIT: raise ValueError("Лист перевищує ліміт Gmail після кодування. Зменште вкладення.")
    return raw
