"""Structured, escaped email designs; no arbitrary HTML or remote preview requests."""
import json
import re
from html import escape
from urllib.parse import urlsplit

PREFIX="mailhunt-design-v1:"
def encode(blocks,color="#bd1926"):
    return PREFIX+json.dumps({"blocks":blocks,"color":color},ensure_ascii=False,separators=(",",":"))

def decode(body):
    if not body.startswith(PREFIX): return None
    data=json.loads(body[len(PREFIX):])
    if not isinstance(data.get("blocks"),list) or len(data["blocks"])>100: raise ValueError("Некоректний макет")
    return data

def color(value,default="#bd1926"):
    return value if re.fullmatch(r"#[0-9a-fA-F]{6}",str(value)) else default

def safe_url(value):
    value=str(value).strip()
    p=urlsplit(value)
    return value if p.scheme in ("https","http") and p.hostname and not p.username and not p.password and not any(c in value for c in "\r\n") else ""

def plain(body):
    design=decode(body)
    if not design:return body
    return "\n\n".join(str(b.get("text",""))+("\n"+str(b.get("url","")) if safe_url(b.get("url","")) else "") for b in design["blocks"])

def render(body,url,inline_count=0,logo=False):
    design=decode(body)
    if not design:return None
    accent=color(design.get("color"))
    rows=[]
    used=set()
    for b in design["blocks"]:
        kind=b.get("kind")
        text=escape(str(b.get("text",""))).replace("\n","<br>")
        link=safe_url(b.get("url",""))
        align=b.get("align","left")
        if align not in ("left","center","right"):align="left"
        if kind=="heading":
            content=f'<div style="font-size:26px;font-weight:bold;color:{accent}">{text}</div>'
        elif kind=="text":
            content=f'<div style="font-size:16px;line-height:1.55">{text}</div>'
        elif kind=="button":
            content=f'<a href="{escape(link,quote=True)}" style="display:inline-block;background:{accent};color:#ffffff;padding:12px 22px;border-radius:5px;text-decoration:none;font-weight:bold">{text}</a>' if link else text
        elif kind=="divider":
            content='<div style="border-top:1px solid #dddddd"></div>'
        elif kind=="image":
            index=b.get("index")
            if not isinstance(index,int) or not 0<=index<inline_count:continue
            used.add(index)
            content=f'<img src="cid:mailhunt-image-{index}" alt="{text}" width="592" style="display:block;width:100%;max-width:592px;height:auto;border:0">'
            if link:content=f'<a href="{escape(link,quote=True)}">{content}</a>'
        else:continue
        rows.append(f'<tr><td align="{align}" style="padding:12px 24px">{content}</td></tr>')
    for i in range(inline_count):
        if i not in used:rows.append(f'<tr><td style="padding:12px 24px"><img src="cid:mailhunt-image-{i}" width="592" style="width:100%;max-width:592px;height:auto"></td></tr>')
    if logo:rows.append('<tr><td style="padding:12px 24px"><img src="cid:mailhunt-signature-logo" alt="POLSKI BRAMY" style="max-width:180px;max-height:85px;height:auto"></td></tr>')
    rows.append(f'<tr><td align="center" style="padding:20px;font-size:12px;color:#777777"><a href="{escape(url,quote=True)}" style="color:#777777">Відписатись від маркетингових повідомлень</a></td></tr>')
    return '<!doctype html><html><body style="margin:0;background:#f2f3f5;font-family:Arial,sans-serif;color:#222222"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td align="center" style="padding:16px 4px"><table role="presentation" width="640" cellspacing="0" cellpadding="0" style="width:100%;max-width:640px;background:#ffffff;border-top:5px solid '+accent+'">'+''.join(rows)+'</table></td></tr></table></body></html>'
