"""One dedicated list per local campaign; never updates existing contact attributes."""
import hashlib
import json

from .mailhunt import now
from .mailhunt_activation import approved_addresses,list_members
from .mailhunt_brevo import BASE_URL,BrevoError


def init_lists(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_provider_lists (
        campaign_id INTEGER PRIMARY KEY, audience_hash TEXT NOT NULL,
        list_id INTEGER, process_id INTEGER, status TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


def _post(api,path,payload,status,key):
    try:
        response=api._session.post(BASE_URL+path,json=payload,
            headers={"api-key":api._key,"Accept":"application/json"},
            timeout=(5,20),allow_redirects=False)
        if response.status_code!=status:
            raise ValueError()
        value=response.json().get(key)
        if type(value) is not int or value<=0:
            raise ValueError()
        return value
    except Exception:
        raise BrevoError("Результат операції невідомий. Перевірте Brevo, не повторюйте автоматично.") from None


def stage_list(con,api,campaign_id,folder_id,confirmed_audience):
    if type(folder_id) is not int or folder_id<=0:
        raise ValueError("Вкажіть ID погодженої папки Brevo")
    audience=approved_addresses(con,campaign_id)
    if not audience or len(audience)>300 or audience!=confirmed_audience:
        raise ValueError("Аудиторія змінилася або перевищує початковий ліміт")
    if audience.intersection(api.suppression_snapshot()):
        raise ValueError("Є блокування у Brevo. Спочатку синхронізуйте стоп-лист")
    fingerprint=hashlib.sha256(json.dumps(sorted(audience)).encode()).hexdigest()
    con.execute("BEGIN IMMEDIATE")
    try:
        if approved_addresses(con,campaign_id)!=audience:
            raise ValueError("Аудиторія змінилася")
        if con.execute("SELECT 1 FROM mh_provider_lists WHERE campaign_id=?",(campaign_id,)).fetchone():
            raise ValueError("Список уже створювався. Перевірте журнал Brevo")
        con.execute("INSERT INTO mh_provider_lists VALUES(?,?,NULL,NULL,'pending',?)",(campaign_id,fingerprint,now()))
        con.commit()
    except Exception:
        con.rollback()
        raise
    try:
        list_id=_post(api,"/contacts/lists",{"folderId":folder_id,"name":f"MailHunt-{campaign_id}-{fingerprint[:12]}"},201,"id")
        with con:
            con.execute("UPDATE mh_provider_lists SET list_id=? WHERE campaign_id=?",(list_id,campaign_id))
        if approved_addresses(con,campaign_id)!=audience:
            raise ValueError("Аудиторія змінилася після створення списку")
        process_id=_post(api,"/contacts/import",{"jsonBody":[{"email":a} for a in sorted(audience)],
                  "listIds":[list_id],"updateExistingContacts":False},202,"processId")
    except Exception:
        with con:
            con.execute("UPDATE mh_provider_lists SET status='unknown' WHERE campaign_id=?",(campaign_id,))
        raise
    with con:
        con.execute("UPDATE mh_provider_lists SET process_id=?,status='import_requested' WHERE campaign_id=?",(process_id,campaign_id))
    return list_id,process_id


def verify_staged_list(con,api,campaign_id):
    row=con.execute("SELECT list_id FROM mh_provider_lists WHERE campaign_id=?",(campaign_id,)).fetchone()
    if not row or not row[0]:
        raise ValueError("Немає ID створеного списку")
    audience=approved_addresses(con,campaign_id)
    if not audience or audience.intersection(api.suppression_snapshot()) or list_members(api,row[0])!=audience:
        raise ValueError("Список ще не готовий або не збігається з дозволеною аудиторією")
    with con:
        con.execute("UPDATE mh_provider_lists SET status='verified' WHERE campaign_id=?",(campaign_id,))
    return row[0]
