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

def branded_html(content,url=None,blocks=None):
    """Quiet editorial brand frame; header/footer copy is editable."""
    from .mailhunt_blocks import brand_sections
    header,signature=brand_sections(blocks or [{"type":"text","text":"Message"}])
    footer=('<a href="'+escape(url,quote=True)+'" style="color:#777777;font-size:11px;text-decoration:underline">'+UNSUBSCRIBE_LABEL+'</a>') if url else ""
    return (
        '<!doctype html><html lang="uk"><head><meta name="viewport" content="width=device-width,initial-scale=1"></head>'
        '<body style="margin:0;padding:0;background-color:#ffffff;font-family:Arial,sans-serif;color:#252525">'
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#ffffff" style="background-color:#ffffff"><tr><td align="center">'
        '<table role="presentation" width="640" cellspacing="0" cellpadding="0" bgcolor="#ffffff" style="width:100%;max-width:640px;background-color:#ffffff">'
        '<tr><td style="padding:28px 24px 24px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>'
        '<td width="45%" valign="middle" style="padding-right:12px"><!--mailhunt-brand-logo--></td>'
        '<td valign="middle" align="right">'+header+'</td></tr></table></td></tr>'
        '<tr><td style="padding:0 24px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>'
        '<td height="2" bgcolor="#b62938" style="background-color:#b62938;border-top:2px solid #b62938;font-size:1px;line-height:1px">&nbsp;</td></tr></table></td></tr>'
        '<tr><td style="padding:32px 24px 36px" id="mailhunt-content">'+content+'<!--mailhunt-brand-images--></td></tr>'
        '<tr><td style="padding:0 24px"><table role="presentation" width="100%" cellspacing="0" cellpadding="0"><tr>'
        '<td height="2" bgcolor="#b62938" style="background-color:#b62938;border-top:2px solid #b62938;font-size:1px;line-height:1px">&nbsp;</td></tr></table></td></tr>'
        '<tr><td style="padding:24px 24px 24px">'+signature+'</td></tr>'
        '<tr><td align="center" bgcolor="#ffffff" style="padding:12px 24px 24px;font-size:11px;color:#777777">'+footer+'</td></tr>'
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
        html=branded_html(content,url,blocks)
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
