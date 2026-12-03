"""Explicitly reviewed, consent-only Gmail batches. No scheduled or automatic sending."""
import base64
from email.message import EmailMessage
from email.utils import formataddr
from .mailhunt import eligible,save_draft,now,normalize_email
from .mailhunt_templates import link_draft,reserve_template,finish_template
from .mailhunt_gmail import account_email,SENDER_NAME
from .mailhunt_optout import sync_one
from .mailhunt_workflow import review_batch

def send_reviewed_batch(con,credentials,sender,review,client,session=None):
    from google.auth.transport.requests import AuthorizedSession
    sender=normalize_email(sender)
    addresses=review["ready"]
    key=review["template_id"]
    if not addresses or len(addresses)>30: raise ValueError("Немає погоджених адрес")
    current=review_batch(con,addresses,key)
    if (current["subject"],current["body"])!=(review["subject"],review["body"]):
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
            fresh=review_batch(con,[email],key)
            if fresh["ready"]!=[email] or (fresh["subject"],fresh["body"])!=(review["subject"],review["body"]):
                results.append((email,"Виключено / змінилася черга")); continue
            url=client.unsubscribe_url(email)
            message=EmailMessage()
            message["From"]=formataddr((SENDER_NAME,sender))
            message["To"]=email
            message["Subject"]=review["subject"]
            message["List-Unsubscribe"]="<"+url+">"
            message["List-Unsubscribe-Post"]="List-Unsubscribe=One-Click"
            message.set_content(review["body"]+"\n\nВідписатися від маркетингових повідомлень POLSKI BRAMY:\n"+url)
            raw=base64.urlsafe_b64encode(message.as_bytes()).decode()
            with con:
                blocked=sync_one(con,client,email)
            if blocked:
                results.append((email,"Відписався")); continue
            con.execute("BEGIN IMMEDIATE")
            try:
                fresh=review_batch(con,[email],key)
                if fresh["ready"]!=[email] or (fresh["subject"],fresh["body"])!=(review["subject"],review["body"]):
                    con.rollback()
                    results.append((email,"Виключено")); continue
                draft=save_draft(con,email,review["subject"],review["body"])
                link_draft(con,draft,key)
                reserve_template(con,draft,email)
                con.execute("INSERT INTO mh_gmail_individual(draft_id,sender,recipient,status,created_at) VALUES(?,?,?,'pending',?)",(draft,sender,email,now()))
                con.commit()
            except Exception:
                con.rollback(); raise
            try:
                response=session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                    json={"raw":raw},timeout=20,allow_redirects=False)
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
            results.append((email,"Gmail прийняв"))
        return results
    finally:
        if own: session.close()
