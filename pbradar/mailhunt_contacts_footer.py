"""Editable contact links and local, embedded monochrome pictograms."""
import io
import re
from html import escape
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageFont

KINDS={"phone":"Телефон","website":"Сайт","instagram":"Instagram","tiktok":"TikTok","linkedin":"LinkedIn","facebook":"Facebook","youtube":"YouTube","telegram":"Telegram","email":"Email","other":"Посилання"}

def defaults():
    return [
        {"kind":"phone","label":"0 800 603 275","url":"tel:+380800603275"},
        {"kind":"website","label":"wisniowski.pl.ua","url":"https://wisniowski.pl.ua/"},
        {"kind":"instagram","label":"Instagram","url":"https://www.instagram.com/wisniowski_ua/"},
        {"kind":"tiktok","label":"TikTok","url":""},
        {"kind":"linkedin","label":"LinkedIn","url":""},
        {"kind":"facebook","label":"Facebook","url":""},
        {"kind":"youtube","label":"YouTube","url":""},
        {"kind":"telegram","label":"Telegram","url":""}]

def normalize(items):
    if not isinstance(items,list) or len(items)>30:raise ValueError("До 30 контактів")
    out=[]
    for item in items:
        if not isinstance(item,dict) or item.get("kind") not in KINDS:raise ValueError("Невідомий тип контакту")
        kind=item["kind"];label=item.get("label","");url=item.get("url","")
        if not isinstance(label,str) or not isinstance(url,str) or len(label)>120 or len(url)>2048:raise ValueError("Некоректний контакт")
        label=label.strip();url=url.strip()
        if url:
            if any(ord(c)<33 for c in url) or "\\" in url:raise ValueError("Некоректне посилання")
            if kind=="phone":
                if not re.fullmatch(r"tel:\+?[0-9]{5,18}",url):raise ValueError("Телефон: tel:+380...")
            elif kind=="email":
                if not re.fullmatch(r"mailto:[^@\s?]+@[^@\s?]+\.[^@\s?]+",url):raise ValueError("Email: mailto:...")
            else:
                p=urlsplit(url)
                if p.scheme not in ("http","https") or not p.hostname or p.username or p.password:raise ValueError("Вкажіть https://...")
        out.append({"kind":kind,"label":label or KINDS[kind],"url":url,"enabled":bool(item.get("enabled",True))})
    return out

def render(items):
    direct=[]; social=[]
    for item in normalize(items):
        if not item["url"] or not item["enabled"]:continue
        k=item["kind"];label=escape(item["label"]);url=escape(item["url"],quote=True)
        title=escape(item["label"],quote=True)
        pic=f'<img src="cid:mailhunt-contact-{k}" alt="{title}" width="22" height="22" style="display:block;width:22px;height:22px;border:0">'
        if k in ("phone","website","email","other"):
            # Non-breaking spaces prevent the telephone number from collapsing into a narrow column.
            label=label.replace(" ","&nbsp;") if k=="phone" else label
            direct.append('<td valign="middle" style="padding:0 8px 0 0"><a href="'+url+'">'+pic+'</a></td><td valign="middle" nowrap="nowrap" style="padding:0 18px 0 0;white-space:nowrap"><a href="'+url+'" style="color:#252525;font-size:13px;text-decoration:none">'+label+'</a></td>')
        else:
            social.append('<td width="38" valign="middle" style="padding:0 12px 0 0"><a href="'+url+'" title="'+title+'">'+pic+'</a></td>')
    def table(cells):
        return '<table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr>'+''.join(cells)+'</tr></table>'
    # Each direct contact has its own row if there are many; icon rows never stretch.
    return '<table role="presentation" width="100%" cellspacing="0" cellpadding="0">'+''.join('<tr><td style="padding:0 0 12px">'+table(direct[i:i+4])+'</td></tr>' for i in range(0,len(direct),4))+''.join('<tr><td style="padding:4px 0 8px">'+table(social[i:i+6])+'</td></tr>' for i in range(0,len(social),6))+'</table>'

def icon(kind):
    # Draw at 3x resolution to preserve sharp edges on high-DPI displays.
    im=Image.new("RGBA",(72,72),(0,0,0,0));d=ImageDraw.Draw(im)
    ink="#252525";white="#ffffff"
    d.rounded_rectangle((3,3,69,69),radius=14,fill=ink)
    def line(points,width=4):d.line(points,fill=white,width=width,joint="curve")
    if kind=="instagram":
        d.rounded_rectangle((17,17,55,55),radius=10,outline=white,width=4);d.ellipse((27,27,45,45),outline=white,width=4);d.ellipse((46,22,50,26),fill=white)
    elif kind=="website":
        d.ellipse((16,16,56,56),outline=white,width=4);d.ellipse((27,16,45,56),outline=white,width=3);line([(17,36),(55,36)],3)
    elif kind=="phone":
        line([(22,19),(18,26),(23,39),(34,50),(47,54),(53,47),(43,38),(37,43),(29,35),(34,29),(25,19),(22,19)],5)
    elif kind=="tiktok":
        line([(39,15),(39,44),(35,49),(27,51),(21,46),(21,39),(27,34),(32,34)],6);line([(39,15),(43,24),(52,29)],6)
    elif kind=="linkedin":
        d.ellipse((18,18,24,24),fill=white);line([(21,30),(21,52)],6);line([(33,52),(33,30),(33,35),(39,30),(46,30),(51,35),(51,52)],6)
    elif kind=="facebook":
        line([(38,56),(38,25),(42,18),(51,18)],7);line([(28,34),(49,34)],6)
    elif kind=="youtube":
        d.rounded_rectangle((15,22,57,50),radius=7,outline=white,width=4);d.polygon([(31,29),(31,43),(44,36)],fill=white)
    elif kind=="telegram":
        d.polygon([(15,32),(57,17),(48,55),(34,43),(27,50),(27,37)],fill=white);d.line([(27,37),(49,25),(34,43)],fill=ink,width=3)
    elif kind=="email":
        d.rounded_rectangle((16,23,56,49),radius=3,outline=white,width=4);line([(17,24),(36,39),(55,24)],3)
    else:
        d.rounded_rectangle((15,27,39,43),radius=7,outline=white,width=4);d.rounded_rectangle((33,27,57,43),radius=7,outline=white,width=4)
    out=io.BytesIO();im.save(out,format="PNG");return out.getvalue()
