"""Validated block documents; plain text remains backwards compatible."""
import json
import re
from html import escape
from urllib.parse import urlsplit

PREFIX="MAILHUNT-BLOCKS-V1:"
TYPES={"heading","text","button","image","divider"}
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
        if k in ("heading","text","button"):
            t=b.get("text","")
            if not isinstance(t,str) or len(t)>20000:
                raise ValueError("Некоректний текст")
            row["text"]=t
            row["color"]=color(b.get("color","#222222" if k!="button" else "#24528a"))
            row["align"]=b.get("align","left")
            if row["align"] not in ("left","center","right"): raise ValueError("Некоректне вирівнювання")
            row["bold"]=bool(b.get("bold",False))
        if k=="button": row["url"]=safe_url(b.get("url",""))
        if k=="image":
            n=b.get("index")
            if type(n) is not int or not 0<=n<100: raise ValueError("Некоректне зображення")
            row["index"]=n
        out.append(row)
    if not any(b.get("text","").strip() or b["type"]=="image" for b in out):
        raise ValueError("Лист порожній")
    return out
def encode_blocks(blocks):
    return PREFIX+json.dumps(validate_blocks(blocks),ensure_ascii=False,separators=(",",":"))
def decode_blocks(body):
    return validate_blocks(json.loads(body[len(PREFIX):])) if body.startswith(PREFIX) else None
def plain_body(body):
    blocks=decode_blocks(body)
    if blocks is None: return body
    return "\n\n".join(b.get("text","")+(" — "+b["url"] if b["type"]=="button" else "") for b in blocks if b["type"] in ("heading","text","button")) or "[Зображення]"
def render_blocks(blocks):
    parts=[]
    for b in validate_blocks(blocks):
        k=b["type"]
        if k=="divider":
            parts.append('<hr style="border:0;border-top:1px solid #d1d5db;margin:20px 0">')
        elif k=="image":
            parts.append(f'<div style="margin:12px 0"><img src="cid:mailhunt-image-{b["index"]}" alt="Зображення" style="display:block;width:100%;max-width:720px;height:auto"></div>')
        else:
            t=escape(b["text"]).replace("\n","<br>")
            align=b["align"]; c=b["color"]
            if k=="button":
                parts.append(f'<div style="text-align:{align};margin:16px 0"><a href="{escape(b["url"],quote=True)}" style="display:inline-block;background-color:{c};color:#ffffff;padding:12px 22px;border-radius:5px;font-weight:bold;text-decoration:none">{t}</a></div>')
            else:
                size="28px" if k=="heading" else "15px"
                weight="bold" if k=="heading" or b["bold"] else "normal"
                parts.append(f'<div style="font-family:Arial,sans-serif;font-size:{size};line-height:1.55;font-weight:{weight};color:{c};text-align:{align};margin:12px 0">{t}</div>')
    return "".join(parts)
def check_images(body,files):
    blocks=decode_blocks(body)
    if blocks is not None:
        count=sum(m.startswith("inline:") for _,m,_ in files)
        if any(b["type"]=="image" and b["index"]>=count for b in blocks):
            raise ValueError("Зображення видалене або не позначене як «В тілі листа».")
