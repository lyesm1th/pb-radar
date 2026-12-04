"""Explicit single-message self-tests, isolated from campaign delivery records."""
import base64
from email.message import EmailMessage
from email.utils import formataddr
from .mailhunt_gmail import account_email,SENDER_NAME
from .mailhunt import normalize_email,now
from .mailhunt_attachments import attach
from .mailhunt_batch import add_marketing_content

def send_template_test(con,credentials,expected,subject,body,files,logo,session=None):
    from google.auth.transport.requests import AuthorizedSession
    expected=normalize_email(expected)
    own=session is None
    session=session or AuthorizedSession(credentials)
    try:
        if account_email(credentials,session).casefold()!=expected.casefold():
            raise ValueError("Акаунт Gmail змінився")
        msg=EmailMessage()
        msg["From"]=formataddr((SENDER_NAME,expected))
        msg["To"]=expected
        msg["Subject"]=subject
        # Render the same HTML footer, but never issue a real opt-out token for a test.
        add_marketing_content(msg,body,"https://example.invalid/mailhunt-test")
        raw=base64.urlsafe_b64encode(attach(msg,files,logo)).decode()
        with con:
            con.execute("""CREATE TABLE IF NOT EXISTS mh_template_tests (
                id INTEGER PRIMARY KEY, sender TEXT NOT NULL, subject TEXT NOT NULL,
                status TEXT NOT NULL, message_id TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)""")
            key=con.execute("INSERT INTO mh_template_tests(sender,subject,status,created_at) VALUES(?,?,'pending',?)",(expected,subject,now())).lastrowid
        try:
            response=session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",json={"raw":raw},timeout=90,allow_redirects=False)
            if response.status_code!=200: raise ValueError()
            mid=response.json().get("id")
            if not isinstance(mid,str) or not mid: raise ValueError()
        except Exception:
            with con: con.execute("UPDATE mh_template_tests SET status='unknown' WHERE id=?",(key,))
            raise ValueError("Результат невідомий. Перевірте Надіслані Gmail перед повтором.") from None
        with con: con.execute("UPDATE mh_template_tests SET status='accepted',message_id=? WHERE id=?",(mid,key))
        return mid
    finally:
        if own: session.close()
