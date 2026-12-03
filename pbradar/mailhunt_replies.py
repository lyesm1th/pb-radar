"""Read only reply headers for previously sent local messages. No inbox harvesting."""
from email.utils import parseaddr
from urllib.parse import quote
from .mailhunt import normalize_email,now
from .mailhunt_gmail import account_email,METADATA_SCOPE

BASE="https://gmail.googleapis.com/gmail/v1/users/me"
def init_replies(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_gmail_replies (
        sender TEXT COLLATE NOCASE NOT NULL, message_id TEXT NOT NULL,
        recipient TEXT NOT NULL COLLATE NOCASE, thread_id TEXT NOT NULL,
        subject TEXT NOT NULL, received TEXT NOT NULL,
        PRIMARY KEY(sender,message_id))""")

def headers(message):
    return {h["name"].lower():str(h.get("value","")) for h in message.get("payload",{}).get("headers",[]) if "name" in h}

def sync_replies(con,credentials,sender,session=None,stop=None):
    from google.auth.transport.requests import AuthorizedSession
    if not credentials.has_scopes([METADATA_SCOPE]):
        raise ValueError("Потрібен додатковий доступ Gmail metadata")
    sender=normalize_email(sender)
    own=session is None
    session=session or AuthorizedSession(credentials)
    def fetch(path,params):
        response=session.get(BASE+path,params=params,timeout=15,allow_redirects=False)
        if response.status_code!=200: raise ValueError("Gmail metadata недоступні")
        data=response.json()
        if not isinstance(data,dict): raise ValueError("Невідома відповідь Gmail")
        return data
    try:
        if account_email(credentials,session).casefold()!=sender.casefold(): raise ValueError("Інший акаунт")
        sent=con.execute("""SELECT recipient,message_id FROM mh_gmail_individual
             WHERE sender=? AND status='accepted' AND message_id<>'' ORDER BY draft_id DESC""",(sender,)).fetchall()
        added=0
        threads={}
        for recipient,mid in sent:
            if stop is not None and stop.is_set(): break
            msg=fetch("/messages/"+quote(mid,safe=""),{"format":"metadata","metadataHeaders":["Message-ID"]})
            tid=msg.get("threadId")
            if not isinstance(tid,str) or not tid: continue
            if tid not in threads:
                threads[tid]=fetch("/threads/"+quote(tid,safe=""),{"format":"metadata","metadataHeaders":["From","Subject","Date","In-Reply-To","References"]}).get("messages",[])
            original=next((m for m in threads[tid] if m.get("id")==mid),None)
            if not original: continue
            for m in threads[tid]:
                if m.get("id")==mid or not m.get("id") or set(m.get("labelIds",[])) & {"SENT","DRAFT","SPAM","TRASH"}: continue
                try:
                    if int(m.get("internalDate",0))<=int(original.get("internalDate",0)): continue
                    h=headers(m)
                    if normalize_email(parseaddr(h.get("from",""))[1]).casefold()!=recipient.casefold(): continue
                except (ValueError,TypeError): continue
                with con:
                    cur=con.execute("INSERT OR IGNORE INTO mh_gmail_replies VALUES(?,?,?,?,?,?)",
                        (sender,m["id"],recipient,tid,h.get("subject","")[:500],h.get("date","")[:100] or now()))
                    added+=cur.rowcount
        return added
    finally:
        if own: session.close()

def reply_rows(con,sender):
    return con.execute("SELECT recipient,subject,received,thread_id FROM mh_gmail_replies WHERE sender=? ORDER BY received DESC",(sender,)).fetchall()
