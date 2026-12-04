"""Local CRM directory, independent of marketing permission and mailing lists."""
import json
from .mailhunt import normalize_email,now
from .bitrix_sync import employee_label,lead_stages,SyncError

FIELDS={
    "company":["TITLE","COMPANY_TYPE","INDUSTRY"],
    "contact":["NAME","LAST_NAME","SECOND_NAME","POST","COMPANY_ID","TYPE_ID"],
    "lead":["TITLE","COMPANY_TITLE","NAME","LAST_NAME","SECOND_NAME","POST","COMPANY_ID","STATUS_ID"],
}
COMMON=["ID","ASSIGNED_BY_ID","EMAIL","PHONE","LAST_COMMUNICATION_TIME"]
OWNER={"lead":1,"contact":3,"company":4}

def multi(row,key):
    return list(dict.fromkeys(str(x["VALUE"]).strip() for x in row.get(key) or []
        if isinstance(x,dict) and x.get("VALUE")))

def init_clients(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_crm_clients (
        portal TEXT NOT NULL, kind TEXT NOT NULL, entity_id INTEGER NOT NULL,
        email TEXT NOT NULL COLLATE NOCASE, payload TEXT NOT NULL,
        PRIMARY KEY(portal,kind,entity_id,email))""")

def collect_clients(api,mine=True,progress=None):
    manager=str(api.profile()["ID"])
    owners={}
    companies={}
    try: stages=lead_stages(api)
    except SyncError: stages={}
    result=[]
    filters={"ASSIGNED_BY_ID":int(manager)} if mine else {}
    for kind,fields in FIELDS.items():
        # Page all accessible cards with email; retain legacy field compatibility.
        if progress: progress(f"Bitrix24: {kind}…")
        try:
            records=list(api.rows("crm."+kind+".list",filter={**filters,"HAS_EMAIL":"Y"},select=COMMON+fields,order={"ID":"ASC"}))
        except SyncError:
            records=list(api.rows("crm."+kind+".list",filter=filters,select=[x for x in COMMON if x!="LAST_COMMUNICATION_TIME"]+fields,order={"ID":"ASC"}))
        for position,r in enumerate(records,1):
            if progress and position%25==0: progress(f"Bitrix24: {kind} {position}/{len(records)} · адрес {len(result)}")
            if mine and str(r.get("ASSIGNED_BY_ID"))!=manager: continue
            if not str(r.get("ID","")).isdigit(): continue
            entity_id=int(r["ID"])
            if kind=="company":
                companies[str(entity_id)]=str(r.get("TITLE") or "")
            emails=[]
            for raw in multi(r,"EMAIL"):
                try: emails.append(normalize_email(raw))
                except ValueError: pass
            if not emails: continue
            person=" ".join(str(r.get(k) or "").strip() for k in ("NAME","SECOND_NAME","LAST_NAME")).strip()
            company=str(r.get("TITLE") or "") if kind=="company" else str(r.get("COMPANY_TITLE") or "")
            company_id=str(r.get("COMPANY_ID") or "")
            if not company and company_id.isdigit() and int(company_id)>0:
                if company_id not in companies:
                    try:
                        c=api.call("crm.company.get",id=int(company_id))
                        companies[company_id]=str(c.get("TITLE") or "") if str(c.get("ID"))==company_id else ""
                    except (SyncError,AttributeError,TypeError): companies[company_id]=""
                company=companies[company_id]
            last=str(r.get("LAST_COMMUNICATION_TIME") or "").strip()
            evidence="Дата комунікації CRM" if last else ""
            if not last:
                try:
                    events=api.call("crm.activity.list",filter={"OWNER_TYPE_ID":OWNER[kind],
                        "OWNER_ID":entity_id,"COMPLETED":"Y","TYPE_ID":[2,4]},
                        select=["ID","START_TIME","TYPE_ID","COMPLETED"],order={"START_TIME":"DESC","ID":"DESC"})
                    if not isinstance(events,list): raise ValueError()
                    e=next((e for e in events if e.get("COMPLETED")=="Y" and str(e.get("TYPE_ID")) in ("2","4") and e.get("START_TIME")),None)
                    if e:
                        last=str(e["START_TIME"])
                        evidence="Завершена активність CRM"
                except (SyncError,ValueError,TypeError,AttributeError):
                    evidence="Історія недоступна"
            stage=str(r.get("STATUS_ID") or "")
            for email in dict.fromkeys(emails):
                result.append(dict(portal=api.portal,kind=kind,entity_id=entity_id,email=email,
                    title=str(r.get("TITLE") or ""),company=company,person=person,post=str(r.get("POST") or ""),
                    phones=multi(r,"PHONE"),owner=employee_label(api,r.get("ASSIGNED_BY_ID"),owners),
                    owner_id=str(r.get("ASSIGNED_BY_ID") or ""),stage=stages.get(stage,stage),
                    category=str(r.get("INDUSTRY") or r.get("COMPANY_TYPE") or r.get("TYPE_ID") or ""),
                    last=last,evidence=evidence,checked_at=now()))
    # Match actual outbound mail to the exact address, not merely a call or a CRM date.
    by_owner={}
    for r in result:
        r["last_email"]=""
        r["email_activity_id"]=""
        r["email_history_status"]="Не підтверджено"
        by_owner.setdefault((OWNER[r["kind"]],str(r["entity_id"])),[]).append(r)
    if progress: progress("Bitrix24: історія вихідних листів…")
    try:
        for event in api.rows("crm.activity.list",filter={"TYPE_ID":4,"DIRECTION":2,"COMPLETED":"Y"},
                select=["ID","OWNER_ID","OWNER_TYPE_ID","TYPE_ID","DIRECTION","COMPLETED","START_TIME","COMMUNICATIONS"],order={"START_TIME":"DESC","ID":"DESC"}):
            if str(event.get("TYPE_ID"))!="4" or str(event.get("DIRECTION"))!="2" or event.get("COMPLETED")!="Y": continue
            matches=by_owner.get((int(event.get("OWNER_TYPE_ID") or 0),str(event.get("OWNER_ID"))),[])
            addresses=set()
            for comm in event.get("COMMUNICATIONS") or []:
                try:
                    if comm.get("TYPE")=="EMAIL": addresses.add(normalize_email(comm["VALUE"]).casefold())
                except (ValueError,KeyError,TypeError,AttributeError): pass
            for r in matches:
                if r["email"].casefold() in addresses and not r["email_activity_id"] and event.get("ID"):
                    r["last_email"]=str(event.get("START_TIME") or "")
                    r["email_activity_id"]=str(event["ID"])
                    r["email_history_status"]="Є вихідний лист CRM"
    except (SyncError,TypeError,ValueError,AttributeError):
        for r in result:
            if not r["email_activity_id"]: r["email_history_status"]="Історія листів недоступна"
    return result

def save_snapshot(con,portal,rows,mine=False,manager=None):
    if any(r["portal"]!=portal for r in rows): raise ValueError("Невірний портал")
    if mine:
        if not manager: raise ValueError("Потрібен ID менеджера")
        for kind,entity_id,email,payload in con.execute("SELECT kind,entity_id,email,payload FROM mh_crm_clients WHERE portal=?",(portal,)).fetchall():
            if str(json.loads(payload).get("owner_id"))==str(manager):
                con.execute("DELETE FROM mh_crm_clients WHERE portal=? AND kind=? AND entity_id=? AND email=?",(portal,kind,entity_id,email))
    else:
        con.execute("DELETE FROM mh_crm_clients WHERE portal=?",(portal,))
    con.executemany("INSERT OR REPLACE INTO mh_crm_clients VALUES(?,?,?,?,?)",
        [(portal,r["kind"],r["entity_id"],r["email"],json.dumps(r,ensure_ascii=False)) for r in rows])

def read_clients(con,query="",contacted_only=True):
    needle=query.strip().casefold()
    rows=[]
    for (payload,) in con.execute("SELECT payload FROM mh_crm_clients"):
        r=json.loads(payload)
        if contacted_only and not r["last"]: continue
        if needle and needle not in " ".join([r["email"],r["company"],r["person"],r["title"],r["owner"],*r["phones"]]).casefold(): continue
        rows.append(r)
    return sorted(rows,key=lambda r:(r["company"].casefold(),r["email"].casefold(),r["kind"],r["entity_id"]))
