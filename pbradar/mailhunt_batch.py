"""Explicitly reviewed, consent-only Gmail batches. No scheduled or automatic sending."""
import base64
import re
from html import escape
from urllib.parse import urlsplit
from email.message import EmailMessage
from email.utils import formataddr
from .mailhunt import eligible,save_draft,now,normalize_email
from .mailhunt_templates import link_draft,reserve_template,finish_template
from .mailhunt_gmail import account_email,SENDER_NAME
from .mailhunt_optout import sync_one
from .mailhunt_workflow import review_batch
from .mailhunt_crm_history import init_crm_history
from .mailhunt_attachments import attach,save_files

UNSUBSCRIBE_LABEL="Відписатись від маркетингових повідомлень"

def branded_html(content,url=None):
    """Fixed brand frame. Only the middle content is editable."""
    footer=('<a href="'+escape(url,quote=True)+'" style="color:#667085;font-size:11px;text-decoration:underline">'+UNSUBSCRIBE_LABEL+'</a>') if url else ""
    return (
        '<!doctype html><html lang="uk"><head><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        '<body style="margin:0;padding:0;background:#eef0f2;font-family:Arial,sans-serif;color:#242830">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#eef0f2"><tr><td align="center" style="padding:16px 6px">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#ffffff" style="max-width:640px;width:100%">'
        '<tr><td bgcolor="#b62938" height="5" style="font-size:1px;line-height:5px">&nbsp;</td></tr>'
        '<tr><td bgcolor="#ffffff" style="padding:22px 24px 18px">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>'
        '<td width="44%" valign="middle" style="padding-right:12px"><!--mailhunt-brand-logo--></td>'
        '<td valign="middle" style="border-left:1px solid #d8dde3;padding-left:14px;font-size:11px;line-height:1.5;color:#475467">'
        'ОФІЦІЙНИЙ ПРЕДСТАВНИК<br><strong style="font-size:14px;color:#161d27">WIŚNIOWSKI В УКРАЇНІ</strong><br>'
        '<strong style="color:#b62938;font-size:13px">14+ років досвіду</strong></td></tr></table></td></tr>'
        '<tr><td bgcolor="#ffffff" style="border-top:1px solid #e5e7eb;padding:24px 24px 32px" id="mailhunt-content">'+content+'<!--mailhunt-brand-images--></td></tr>'
        '<tr><td bgcolor="#141c28" style="padding:26px 24px;color:#ffffff">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr><td valign="top" style="color:#ffffff;font-size:19px;font-weight:bold;line-height:1.2">POLSKI BRAMY</td></tr>'
        '<tr><td style="padding-top:12px;color:#cbd5e1;font-size:13px;line-height:1.7">Ворота · Огородження · Автоматика<br>Підбір · Монтаж · Сервіс</td></tr>'
        '<tr><td style="padding-top:18px"><a href="https://wisniowski.pl.ua/" style="font-size:14px;color:#ffffff;text-decoration:underline;font-weight:bold">wisniowski.pl.ua</a></td></tr>'
        '<tr><td style="padding-top:20px"><div style="height:3px;width:48px;background:#b62938;font-size:1px;line-height:3px">&nbsp;</div></td></tr>'
        '</table></td></tr>'
        '<tr><td align="center" bgcolor="#eef0f2" style="padding:16px 12px;font-size:11px;line-height:1.5;color:#667085">'+footer+'</td></tr>'
        '</table></td></tr></table></body></html>')

def add_marketing_content(message,body,url):
    # Plain text or validated structured blocks; never arbitrary HTML.
    parsed=urlsplit(url)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or any(c in url for c in "\r\n"):
        raise ValueError("Некоректне HTTPS-посилання відписки")
    from .mailhunt_blocks import decode_blocks,plain_body,render_blocks
    blocks=decode_blocks(body)
    message.set_content(plain_body(body)+"\n\n"+UNSUBSCRIBE_LABEL+":\n"+url)
    parts=[]
    position=0
    for match in re.finditer(r'https?://[^\s<>"]+',body):
        parts.append(escape(body[position:match.start()]))
        link=match.group().rstrip(".,;:!?)]")
        parts.append('<a href="'+escape(link,quote=True)+'" style="color:#24528a;text-decoration:underline">'+escape(link)+'</a>')
        parts.append(escape(match.group()[len(link):]))
        position=match.end()
    parts.append(escape(body[position:]))
    content="".join(parts).replace("\r\n","\n").replace("\r","\n").replace("\n","<br>\n")
    if blocks is not None: content=render_blocks(blocks)
    html=(
        '<!doctype html><html lang="uk"><body style="margin:0;padding:0;font-family:Arial,sans-serif;font-size:14px;line-height:1.5;color:#222">'
        '<div style="max-width:720px">'+content+'</div>'
        '<div style="margin-top:24px"><a href="'+escape(url,quote=True)+'" '
        'style="display:inline-block;background-color:#f5f5f5;border:1px solid #c7c7c7;border-radius:5px;'
        'padding:7px 12px;font-family:Arial,sans-serif;font-size:12px;line-height:1.4;color:#404040;text-decoration:none">'
        +UNSUBSCRIBE_LABEL+'</a></div></body></html>')
    if blocks is not None:
        html=branded_html(content,url)
    message.add_alternative(html,subtype="html")

def send_reviewed_batch(con,credentials,sender,review,client,session=None):
    from google.auth.transport.requests import AuthorizedSession
    with con:
        init_crm_history(con)
    sender=normalize_email(sender)
    addresses=review["ready"]
    key=review["template_id"]
    if not addresses or len(addresses)>30: raise ValueError("Немає погоджених адрес")
    repeats=review.get("repeat_approved",{})
    current=review_batch(con,addresses,key,repeats)
    if (current["subject"],current["body"],current["file_signature"])!=(review["subject"],review["body"],review.get("file_signature",())):
        raise ValueError("Шаблон змінився. Повторіть перегляд")
    own=session is None
    session=session or AuthorizedSession(credentials)
    results=[]
    try:
        if account_email(credentials,session).casefold()!=sender.casefold():
            raise ValueError("Акаунт Gmail змінився")
        for email in addresses:
            # The remote check must succeed before any mail is transmitted.
            with con:
                blocked=sync_one(con,client,email)
            if blocked or not eligible(con,email,marketing=True):
                results.append((email,"Виключено")); continue
            fresh=review_batch(con,[email],key,repeats)
            if fresh["ready"]!=[email] or (fresh["subject"],fresh["body"],fresh["file_signature"])!=(review["subject"],review["body"],review.get("file_signature",())):
                results.append((email,"Виключено / змінилася черга")); continue
            url=client.unsubscribe_url(email)
            message=EmailMessage()
            message["From"]=formataddr((SENDER_NAME,sender))
            message["To"]=email
            message["Subject"]=review["subject"]
            message["List-Unsubscribe"]="<"+url+">"
            message["List-Unsubscribe-Post"]="List-Unsubscribe=One-Click"
            add_marketing_content(message,review["body"],url)
            raw=base64.urlsafe_b64encode(attach(message,review.get("files",[]),review.get("logo"))).decode()
            with con:
                blocked=sync_one(con,client,email)
            if blocked:
                results.append((email,"Відписався")); continue
            con.execute("BEGIN IMMEDIATE")
            try:
                fresh=review_batch(con,[email],key,repeats)
                if fresh["ready"]!=[email] or (fresh["subject"],fresh["body"],fresh["file_signature"])!=(review["subject"],review["body"],review.get("file_signature",())):
                    con.rollback()
                    results.append((email,"Виключено")); continue
                draft=save_draft(con,email,review["subject"],review["body"])
                link_draft(con,draft,key)
                save_files(con,"draft",draft,review.get("files",[]))
                save_files(con,"draft_logo",draft,[review["logo"]] if review.get("logo") else [])
                reserve_template(con,draft,email,repeats.get(email))
                con.execute("INSERT INTO mh_gmail_individual(draft_id,sender,recipient,status,created_at) VALUES(?,?,?,'pending',?)",(draft,sender,email,now()))
                con.commit()
            except Exception:
                con.rollback(); raise
            try:
                response=session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json={"raw":raw},timeout=90,allow_redirects=False)
                if response.status_code!=200: raise ValueError()
                mid=response.json().get("id")
                if not isinstance(mid,str) or not mid: raise ValueError()
            except Exception:
                with con:
                    con.execute("UPDATE mh_gmail_individual SET status='unknown' WHERE draft_id=?",(draft,))
                    finish_template(con,draft,"unknown")
                results.append((email,"Невизначено; чергу зупинено"))
                break
            with con:
                con.execute("UPDATE mh_gmail_individual SET status='accepted',message_id=? WHERE draft_id=?",(mid,draft))
                finish_template(con,draft,"accepted")
                con.execute("INSERT OR IGNORE INTO mh_crm_history(draft_id,status,updated_at) VALUES(?,'pending',?)",(draft,now()))
            results.append((email,"Gmail прийняв"))
        return results
    finally:
        if own: session.close()
