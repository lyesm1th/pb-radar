"""Local mail work queue. Membership is never evidence of consent."""
from .mailhunt import normalize_email,save_address,eligible,now
from .mailhunt_attachments import read_files,read_logo,signature

def init_workflow(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_work_email (
        email TEXT PRIMARY KEY COLLATE NOCASE, added_at TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS mh_crm_membership (
        email TEXT NOT NULL COLLATE NOCASE, portal TEXT NOT NULL,
        kind TEXT NOT NULL, entity_id INTEGER NOT NULL, PRIMARY KEY(email,portal,kind,entity_id))""")

def import_crm_contacts(con,rows):
    seen=set()
    for r in rows:
        email=save_address(con,r["email"],r.get("company") or r.get("person") or r.get("title") or "",
                           "Bitrix24 "+r["kind"]+" #"+str(r["entity_id"]))
        con.execute("INSERT OR IGNORE INTO mh_crm_membership VALUES(?,?,?,?)",
                    (email,r["portal"],r["kind"],r["entity_id"]))
        seen.add(email.casefold())
    return len(seen)

def unique_addresses(addresses):
    result={}
    for raw in addresses:
        email=normalize_email(raw)
        result.setdefault(email.casefold(),email)
    return list(result.values())

def add_work(con,addresses):
    addresses=unique_addresses(addresses)
    if not 1<=len(addresses)<=30:
        raise ValueError("Виберіть від 1 до 30 адрес")
    for email in addresses:
        if not con.execute("SELECT 1 FROM mh_addresses WHERE email=?",(email,)).fetchone():
            raise ValueError("Контакт відсутній")
        con.execute("INSERT OR IGNORE INTO mh_work_email VALUES(?,?)",(email,now()))
    return len(addresses)

def remove_work(con,addresses):
    for email in addresses:
        con.execute("DELETE FROM mh_work_email WHERE email=?",(normalize_email(email),))

def work_rows(con,only_work=False):
    rows=[dict(email=r[0],company=r[1],source=r[2],crm=bool(r[3]),work=bool(r[4]),status=r[5],last_email="")
            for r in con.execute("""SELECT a.email,a.company,a.source,
            EXISTS(SELECT 1 FROM mh_crm_membership c WHERE c.email=a.email),
            EXISTS(SELECT 1 FROM mh_work_email w WHERE w.email=a.email),
            CASE WHEN EXISTS(SELECT 1 FROM mh_suppression s WHERE s.email=a.email) THEN 'Стоп-лист'
            WHEN a.basis='marketing_opt_in' AND a.evidence<>'' THEN 'Погоджено маркетинг'
            WHEN a.basis='requested_reply' AND a.evidence<>'' THEN 'Запит на матеріали'
            ELSE 'Очікує згоди' END
            FROM mh_addresses a WHERE (?=0 OR EXISTS(SELECT 1 FROM mh_work_email w WHERE w.email=a.email))
            ORDER BY a.company,a.email""",(int(only_work),))]
    if con.execute("SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=\'mh_crm_clients\'").fetchone():
        import json
        history={}
        for email,payload in con.execute("SELECT email,payload FROM mh_crm_clients"):
            item=json.loads(payload)
            if item.get("email_activity_id"):
                value=item.get("last_email") or "Є лист CRM"
                history[email.casefold()]=max(history.get(email.casefold(),""),value)
        for row in rows: row["last_email"]=history.get(row["email"].casefold(),"")
    return rows

def review_batch(con,addresses,template_id,repeat_approved=None):
    repeat_approved=repeat_approved or {}
    addresses=unique_addresses(addresses)
    if not 1<=len(addresses)<=30:
        raise ValueError("Виберіть від 1 до 30 адрес")
    row=con.execute("SELECT subject,body FROM mh_templates WHERE id=?",(template_id,)).fetchone()
    if not row: raise ValueError("Шаблон не знайдено")
    ready=[]; excluded=[]; repeat_candidates={}; approved={}
    for email in addresses:
        if not con.execute("SELECT 1 FROM mh_work_email WHERE email=?",(email,)).fetchone():
            excluded.append((email,"Не в роботі")); continue
        if not eligible(con,email,marketing=True):
            excluded.append((email,"Немає згоди або стоп-лист")); continue
        previous=con.execute("SELECT draft_id,status FROM mh_template_delivery WHERE email=? AND template_id=?",(email,template_id)).fetchone()
        if previous:
            if previous[1]!="accepted":
                excluded.append((email,"Попереднє відправлення не підтверджено")); continue
            repeat_candidates[email]=previous[0]
            if repeat_approved.get(email)!=previous[0]:
                excluded.append((email,"Шаблон уже передавався")); continue
            approved[email]=previous[0]
        elif email in repeat_approved:
            excluded.append((email,"Історія змінилася; оновіть перегляд")); continue
        stored=con.execute("SELECT email FROM mh_addresses WHERE email=?",(email,)).fetchone()
        ready.append(stored[0])
    files=read_files(con,"template",template_id)
    logo=read_logo(con)
    return dict(template_id=template_id,subject=row[0],body=row[1],ready=ready,excluded=excluded,repeat_candidates=repeat_candidates,repeat_approved=approved,files=files,logo=logo,file_signature=signature(files+([logo] if logo else [])))
