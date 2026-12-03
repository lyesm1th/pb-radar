"""Read-only identity reconciliation. A missing match never proves CRM absence."""
import json
from .mailhunt import normalize_email, now
from .core import parse_ua_phones

KINDS = ("LEAD", "CONTACT", "COMPANY")


def init_identity(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_crm_identity (
        email TEXT NOT NULL COLLATE NOCASE, phone TEXT NOT NULL,
        email_matches TEXT NOT NULL, phone_matches TEXT NOT NULL,
        checked_at TEXT NOT NULL, PRIMARY KEY(email,phone)
    )""")


def find_matches(api, channel, value):
    if channel not in ("EMAIL","PHONE"):
        raise ValueError("Невідомий тип звірки")
    result = {}
    for kind in KINDS:
        data = api.call("crm.duplicate.findbycomm", entity_type=kind,
                        type=channel, values=[value])
        if data == []:
            data = {}
        if not isinstance(data,dict) or any(k != kind for k in data):
            raise ValueError("Неочікувана відповідь CRM")
        ids = data.get(kind, [])
        if not isinstance(ids,list) or any(not str(i).isdigit() or int(i)<=0 for i in ids):
            raise ValueError("Некоректні ID CRM")
        result[kind] = sorted({int(i) for i in ids})
    return result


def lookup_identity(api, email, phone=""):
    email = normalize_email(email)
    phone = phone.strip()
    if phone:
        phones = parse_ua_phones(phone)
        if len(phones)!=1:
            raise ValueError("Вкажіть один коректний український номер")
        phone = phones[0]
    email_matches = find_matches(api,"EMAIL",email)
    phone_matches = find_matches(api,"PHONE",phone) if phone else {}
    return {"email":email,"phone":phone,"email_matches":email_matches,
            "phone_matches":phone_matches,"checked_at":now()}


def save_identity(con, result):
    con.execute("""INSERT INTO mh_crm_identity(email,phone,email_matches,phone_matches,checked_at)
        VALUES(?,?,?,?,?) ON CONFLICT(email,phone) DO UPDATE SET
        email_matches=excluded.email_matches,phone_matches=excluded.phone_matches,
        checked_at=excluded.checked_at""",
        (result["email"],result["phone"],json.dumps(result["email_matches"],sort_keys=True),
         json.dumps(result["phone_matches"],sort_keys=True),result["checked_at"]))


def identity_status(email_matches,phone_matches,phone):
    if any(email_matches.values()):
        return "Є в CRM — email"
    if any(phone_matches.values()):
        return "Можливий клієнт CRM — телефон"
    return "Не знайдено у доступній CRM" if phone else "Email не знайдено; телефон не перевірено"


def identity_rows(con):
    return [dict(email=r[0],phone=r[1],email_matches=json.loads(r[2]),phone_matches=json.loads(r[3]),
                 checked_at=r[4],status=identity_status(json.loads(r[2]),json.loads(r[3]),r[1]))
            for r in con.execute("SELECT email,phone,email_matches,phone_matches,checked_at FROM mh_crm_identity ORDER BY checked_at DESC,email")]
