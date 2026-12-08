"""Validated block documents; plain text remains backwards compatible."""
import json
import re
from html import escape
from urllib.parse import urlsplit

PREFIX="MAILHUNT-BLOCKS-V1:"
TYPES={"heading","text","button","image","divider","hero","features","space","contacts"}
FONTS={"Arial":"Arial, sans-serif","Verdana":"Verdana, sans-serif","Georgia":"Georgia, serif","Tahoma":"Tahoma, sans-serif","Trebuchet MS":"Trebuchet MS, sans-serif","Times New Roman":"Times New Roman, serif"}
def safe_url(value):
    if not isinstance(value,str) or any(ord(c)<33 for c in value) or "\\" in value:
        raise ValueError("Некоректне посилання")
    p=urlsplit(value)
    if p.scheme not in ("https","http") or not p.hostname or p.username or p.password:
        raise ValueError("Вкажіть HTTP(S)-посилання")
    return value
def color(value):
    if not isinstance(value,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}",value):
        raise ValueError("Некоректний колір")
    return value.lower()
def validate_blocks(blocks):
    if not isinstance(blocks,list) or not 1<=len(blocks)<=100:
        raise ValueError("Додайте від 1 до 100 блоків")
    out=[]
    for b in blocks:
        if not isinstance(b,dict) or b.get("type") not in TYPES:
            raise ValueError("Невідомий блок")
        k=b["type"]
        row={"type":k}
        section=b.get("section","body")
        if section not in ("header","body","footer"): raise ValueError("Некоректна секція")
        if section!="body": row["section"]=section
        if k in ("heading","text","button","hero","features"):
            t=b.get("text","")
            if not isinstance(t,str) or len(t)>20000:
                raise ValueError("Некоректний текст")
            row["text"]=t
            row["color"]=color(b.get("color","#222222" if k!="button" else "#24528a"))
            row["align"]=b.get("align","left")
            if row["align"] not in ("left","center","right"): raise ValueError("Некоректне вирівнювання")
            row["bold"]=bool(b.get("bold",k in ("heading","hero","button")))
            row["italic"]=bool(b.get("italic",False))
            row["underline"]=bool(b.get("underline",False))
            row["font"]=b.get("font","Arial")
            row["size"]=b.get("size",32 if k=="hero" else 28 if k=="heading" else 15)
            row["line_height"]=b.get("line_height",1.5)
            row["spacing"]=b.get("spacing",0)
            if type(row["line_height"]) not in (float,int) or not 1<=row["line_height"]<=2.5 or type(row["spacing"]) is not int or not 0<=row["spacing"]<=5: raise ValueError("Некоректний інтервал")
            row["background"]=color(b.get("background","#252a32" if k=="hero" else "#eef0f2" if k=="features" else "#ffffff"))
            if row["font"] not in FONTS or type(row["size"]) is not int or not 10<=row["size"]<=64: raise ValueError("Некоректний шрифт або розмір")
        if k=="contacts":
            from .mailhunt_contacts_footer import normalize
            row["items"]=normalize(b.get("items",[]))
        if k=="space":
            row["height"]=b.get("height",24)
            if type(row["height"]) is not int or not 8<=row["height"]<=100: raise ValueError("Некоректний відступ")
        if k=="button": row["url"]=safe_url(b.get("url",""))
        if k=="image":
            n=b.get("index")
            if type(n) is not int or not 0<=n<100: raise ValueError("Некоректне зображення")
            row["index"]=n
            row["width"]=b.get("width",100)
            row["align"]=b.get("align","center")
            if type(row["width"]) is not int or not 20<=row["width"]<=100 or row["align"] not in ("left","center","right"): raise ValueError("Некоректний розмір зображення")
        out.append(row)
    if not any((b.get("text","").strip() or b["type"]=="image") and b.get("section","body")=="body" for b in out):
        raise ValueError("Лист порожній")
    return out
def encode_blocks(blocks):
    return PREFIX+json.dumps(validate_blocks(blocks),ensure_ascii=False,separators=(",",":"))
def decode_blocks(body):
    return validate_blocks(json.loads(body[len(PREFIX):])) if body.startswith(PREFIX) else None
def plain_body(body):
    blocks=decode_blocks(body)
    if blocks is None: return body
    return "\n\n".join(b.get("text","")+(" — "+b["url"] if b["type"]=="button" else "") for b in blocks if b["type"] in ("heading","text","button","hero","features")) or "[Зображення]"
def render_blocks(blocks,section="body"):
    parts=[]
    for b in validate_blocks(blocks):
        if b.get("section","body")!=section: continue
        k=b["type"]
        if k=="contacts":
            from .mailhunt_contacts_footer import render
            parts.append(render(b["items"]))
        elif k=="divider":
            parts.append('<hr style="border:0;border-top:1px solid #d1d5db;margin:20px 0">')
        elif k=="space":
            parts.append(f'<div style="height:{b["height"]}px;line-height:{b["height"]}px">&nbsp;</div>')
        elif k=="image":
            w=round(592*b["width"]/100)
            parts.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="{b["align"]}" style="padding:12px 0"><img src="cid:mailhunt-image-{b["index"]}" alt="Зображення" width="{w}" style="display:block;width:{b["width"]}%;max-width:{w}px;height:auto;border:0"></td></tr></table>')
        else:
            t=escape(b["text"]).replace("\n","<br>")
            align=b["align"]; c=b["color"]
            font=FONTS[b["font"]]; size=b["size"]; weight="bold" if b["bold"] else "normal"
            decoration="underline" if b["underline"] else "none"
            italic="italic" if b["italic"] else "normal"
            style=f"font-family:{font};font-size:{size}px;font-weight:{weight};font-style:{italic};text-decoration:{decoration};"
            if k=="button":
                parts.append(f'<div style="text-align:{align};margin:16px 0"><a href="{escape(b["url"],quote=True)}" style="display:inline-block;background-color:{c};color:#ffffff;padding:12px 22px;border-radius:5px;{style}">{t}</a></div>')
            else:
                pad="28px 24px" if k=="hero" else "16px" if k=="features" else "0"
                border="border-left:4px solid #b62938;" if k=="hero" else ""
                parts.append(f'<div style="{style}line-height:{b["line_height"]};letter-spacing:{b["spacing"]}px;color:{c};background-color:{b["background"]};text-align:{align};padding:{pad};{border}margin:12px 0">{t}</div>')
    return "".join(parts)
def default_brand_blocks():
    from .mailhunt_contacts_footer import defaults
    return [
        {"type":"text","section":"header","text":"ОФІЦІЙНИЙ ПРЕДСТАВНИК WIŚNIOWSKI В УКРАЇНІ","size":11,"color":"#555555","align":"right"},
        {"type":"contacts","section":"footer","items":defaults()}]
def brand_sections(blocks):
    explicit=any(b.get("section") in ("header","footer") for b in blocks)
    source=blocks if explicit else default_brand_blocks()+blocks
    return render_blocks(source,"header"),render_blocks(source,"footer")
def check_images(body,files):
    blocks=decode_blocks(body)
    if blocks is not None:
        count=sum(m.startswith("inline:") for _,m,_ in files)
        if any(b["type"]=="image" and b["index"]>=count for b in blocks):
            raise ValueError("Зображення видалене або не позначене як «В тілі листа».")
