"""Gmail send-only OAuth, no mailbox reading, no bulk delivery."""
import base64
import json
from email.message import EmailMessage
from email.utils import formataddr
from datetime import datetime, timezone

from .bitrix_sync import _dpapi
from .mailhunt import normalize_email, now

SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email",
          "https://www.googleapis.com/auth/gmail.send"]
METADATA_SCOPE = "https://www.googleapis.com/auth/gmail.metadata"
SETTING = "mailhunt_gmail_oauth_dpapi_v1"
SENDER_NAME = "POLSKI BRAMY"
PREFIX = b"MailHunt:Gmail:v1\x00"


def seal_credentials(credentials, address):
    raw=json.dumps({"credentials":json.loads(credentials.to_json()),"address":normalize_email(address)}).encode()
    return base64.b64encode(_dpapi(PREFIX+raw)).decode()


def restore_credentials(value):
    from google.oauth2.credentials import Credentials
    raw=_dpapi(base64.b64decode(value,validate=True),True)
    if not raw.startswith(PREFIX):
        raise ValueError("Некоректне сховище Gmail")
    data=json.loads(raw[len(PREFIX):])
    stored=data["credentials"]
    scopes=SCOPES+[METADATA_SCOPE] if METADATA_SCOPE in (stored.get("scopes") or []) else SCOPES
    return Credentials.from_authorized_user_info(stored,scopes),normalize_email(data["address"])


def account_email(credentials, session=None):
    from google.auth.transport.requests import AuthorizedSession
    own=session is None
    session=session or AuthorizedSession(credentials)
    try:
        response=session.get("https://openidconnect.googleapis.com/v1/userinfo",timeout=90,allow_redirects=False)
        if response.status_code!=200:
            raise ValueError("Не вдалося перевірити акаунт Google")
        data=response.json()
        if data.get("email_verified") is not True:
            raise ValueError("Email Google не підтверджено")
        return normalize_email(data["email"])
    finally:
        if own:
            session.close()


class GmailSetupError(ValueError):
    """Only fixed, safe diagnostics; never include OAuth URLs or tokens."""


def setup_error(stage, exc):
    if isinstance(exc, GmailSetupError):
        return str(exc)
    code = getattr(exc, "error", None)
    known = {"access_denied": "Доступ відхилено. Перевірте Test users та дозволи.",
             "invalid_grant": "Дозвіл прострочено або відкликано. Підключіть Gmail заново.",
             "invalid_client": "Перевірте OAuth Client ID та JSON.",
             "redirect_uri_mismatch": "Потрібен клієнт типу Desktop app.",
             "invalid_scope": "Перевірте Data Access у Google Cloud."}
    if isinstance(code, str) and code in known:
        return stage + ": " + known[code]
    if isinstance(exc, (TimeoutError, AttributeError)) and stage == "Авторизація Google":
        return stage + ": не завершено локальне повернення з браузера (" + type(exc).__name__ + ")."
    # Exception class only; arbitrary exception text can contain secrets.
    return stage + ": " + type(exc).__name__ + ". Перевірте налаштування або зверніться до розробника."


def authorize(path,expected,read_replies=False):
    from google_auth_oauthlib.flow import InstalledAppFlow
    expected=normalize_email(expected)
    try:
        with open(path,encoding="utf-8-sig") as stream:
            config=json.load(stream)
        installed=config.get("installed",{})
        if (not installed.get("client_id","").endswith(".apps.googleusercontent.com")
            or installed.get("auth_uri") not in ("https://accounts.google.com/o/oauth2/auth",
                                                  "https://accounts.google.com/o/oauth2/v2/auth")
            or installed.get("token_uri")!="https://oauth2.googleapis.com/token"):
            raise GmailSetupError("Потрібен оригінальний OAuth JSON типу Desktop app від Google")
        flow=InstalledAppFlow.from_client_config(config,SCOPES+([METADATA_SCOPE] if read_replies else []),autogenerate_code_verifier=True)
    except Exception as exc:
        raise GmailSetupError(setup_error("OAuth JSON",exc)) from None
    try:
        creds=flow.run_local_server(host="127.0.0.1",port=0,open_browser=True,
                                   authorization_prompt_message=None,
                                   success_message="Google authorization received. Return to MailHunt.",
                                   timeout_seconds=180,prompt="consent",login_hint=expected)
    except Exception as exc:
        raise GmailSetupError(setup_error("Авторизація Google",exc)) from None
    try:
        actual=account_email(creds)
    except Exception as exc:
        raise GmailSetupError(setup_error("Перевірка акаунта Google",exc)) from None
    if not creds.refresh_token:
        raise GmailSetupError("Google не повернув refresh token. Підключіть Gmail заново.")
    if actual.casefold()!=expected.casefold():
        raise GmailSetupError("Вибрано інший акаунт Google")
    return creds,expected


def init_gmail_log(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_gmail_tests (
        id INTEGER PRIMARY KEY, sender TEXT NOT NULL, status TEXT NOT NULL,
        message_id TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    """)


def send_self_test(con, credentials, expected, session=None):
    from google.auth.transport.requests import AuthorizedSession
    expected=normalize_email(expected)
    own=session is None
    session=session or AuthorizedSession(credentials)
    try:
        if account_email(credentials,session).casefold()!=expected.casefold():
            raise ValueError("Акаунт Gmail змінився")
        message=EmailMessage()
        message["From"]=formataddr((SENDER_NAME,expected))
        message["To"]=expected
        message["Subject"]="POLSKI BRAMY: тест поштового підключення"
        message.set_content("Тест поштового підключення POLSKI BRAMY. Реклами немає.")
        raw=base64.urlsafe_b64encode(message.as_bytes()).decode()
        con.execute("BEGIN IMMEDIATE")
        try:
            if con.execute("SELECT 1 FROM mh_gmail_tests WHERE sender=? COLLATE NOCASE AND status IN ('pending','unknown')",(expected,)).fetchone():
                raise ValueError("Є тест з невідомим результатом. Перевірте Надіслані в Gmail.")
            row=con.execute("INSERT INTO mh_gmail_tests(sender,status,created_at) VALUES(?,'pending',?)",(expected,now())).lastrowid
            con.commit()
        except Exception:
            con.rollback()
            raise
        try:
            response=session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                                  json={"raw":raw},timeout=90,allow_redirects=False)
            if response.status_code!=200:
                raise ValueError()
            mid=response.json().get("id")
            if not isinstance(mid,str) or not mid:
                raise ValueError()
        except Exception:
            with con:
                con.execute("UPDATE mh_gmail_tests SET status='unknown' WHERE id=?",(row,))
            raise ValueError("Результат тесту не підтверджено. Перевірте Надіслані в Gmail; не повторюйте автоматично.") from None
        with con:
            con.execute("UPDATE mh_gmail_tests SET status='accepted',message_id=? WHERE id=?",(mid,row))
        return mid
    finally:
        if own:
            session.close()


def init_individual_log(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_gmail_individual (
        draft_id INTEGER PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL,
        status TEXT NOT NULL, message_id TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    """)


def send_requested_draft(con,credentials,expected,draft_id,reviewed,session=None,reviewed_files=None):
    """Send one reviewed response to an explicitly requesting contact, not a campaign."""
    from google.auth.transport.requests import AuthorizedSession
    from .mailhunt import eligible
    from .mailhunt_templates import init_templates,reserve_template,finish_template
    with con:
        init_templates(con)
    expected=normalize_email(expected)
    own=session is None
    session=session or AuthorizedSession(credentials)
    try:
        if account_email(credentials,session).casefold()!=expected.casefold():
            raise ValueError("Акаунт Gmail змінився")
        con.execute("BEGIN IMMEDIATE")
        try:
            row=con.execute("SELECT email,subject,body FROM mh_drafts WHERE id=?",(draft_id,)).fetchone()
            if row is None or tuple(row)!=tuple(reviewed):
                raise ValueError("Чернетка змінилася")
            recipient,subject,body=row
            basis=con.execute("SELECT basis FROM mh_addresses WHERE email=?",(recipient,)).fetchone()
            if not basis or basis[0]!="requested_reply" or not eligible(con,recipient):
                raise ValueError("Потрібен підтверджений запит клієнта; перевірте стоп-лист")
            if con.execute("SELECT 1 FROM mh_gmail_individual WHERE draft_id=?",(draft_id,)).fetchone():
                raise ValueError("Ця чернетка вже передавалася. Перевірте Надіслані Gmail.")
            reserve_template(con,draft_id,recipient)
            message=EmailMessage()
            message["From"]=formataddr((SENDER_NAME,expected))
            message["To"]=normalize_email(recipient)
            message["Subject"]=subject
            from .mailhunt_blocks import decode_blocks,plain_body,render_blocks,check_images
            blocks=decode_blocks(body)
            message.set_content(plain_body(body))
            if blocks is not None:
                from .mailhunt_batch import branded_html
                message.add_alternative(branded_html(render_blocks(blocks),blocks=blocks),subtype="html")
            from .mailhunt_attachments import read_files,attach,signature
            logos=read_files(con,"draft_logo",draft_id)
            files=read_files(con,"draft",draft_id)
            check_images(body,files)
            if reviewed_files is not None and signature(files+logos)!=reviewed_files:
                raise ValueError("Вкладення змінилися")
            raw=base64.urlsafe_b64encode(attach(message,files,logos[0] if logos else None)).decode()
            con.execute("INSERT INTO mh_gmail_individual(draft_id,sender,recipient,status,created_at) VALUES(?,?,?,'pending',?)",
                        (draft_id,expected,recipient,now()))
            con.commit()
        except Exception:
            con.rollback()
            raise
        try:
            response=session.post("https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                                  json={"raw":raw},timeout=90,allow_redirects=False)
            if response.status_code!=200:
                raise ValueError()
            mid=response.json().get("id")
            if not isinstance(mid,str) or not mid:
                raise ValueError()
        except Exception:
            with con:
                con.execute("UPDATE mh_gmail_individual SET status='unknown' WHERE draft_id=?",(draft_id,))
                finish_template(con,draft_id,"unknown")
            raise ValueError("Результат невідомий. Не повторюйте без перевірки Gmail.") from None
        with con:
            con.execute("UPDATE mh_gmail_individual SET status='accepted',message_id=? WHERE draft_id=?",(mid,draft_id))
            finish_template(con,draft_id,"accepted")
        return mid
    finally:
        if own:
            session.close()
