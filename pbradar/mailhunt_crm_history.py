"""Log accepted marketing sends in existing Bitrix leads only. Never send mail via CRM."""
import hashlib
from .core import read_setting
from .bitrix_sync import Bitrix,unseal,positive_id
from .mailhunt import normalize_email,now

def init_crm_history(con):
    con.execute("""CREATE TABLE IF NOT EXISTS mh_crm_history (
        draft_id INTEGER PRIMARY KEY, portal TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL, lead_id INTEGER, comment_id INTEGER,
        updated_at TEXT NOT NULL)""")

def mark(con,draft,portal,status,lead=None,comment=None):
    with con:
        con.execute("""INSERT INTO mh_crm_history VALUES(?,?,?,?,?,?)
        ON CONFLICT(draft_id) DO UPDATE SET portal=excluded.portal,status=excluded.status,
        lead_id=excluded.lead_id,comment_id=excluded.comment_id,updated_at=excluded.updated_at""",
        (draft,portal,status,lead,comment,now()))

def sync_draft(con,api,draft):
    """Only an accepted batch record may produce a comment."""
    with con:
        init_crm_history(con)
    row=con.execute("""SELECT g.sender,g.recipient,g.message_id,g.created_at,d.subject,d.body,t.name
        FROM mh_gmail_individual g JOIN mh_drafts d ON d.id=g.draft_id
        JOIN mh_draft_templates dt ON dt.draft_id=d.id
        LEFT JOIN mh_templates t ON t.id=dt.template_id
        JOIN mh_crm_history h ON h.draft_id=d.id
        WHERE g.draft_id=? AND g.status='accepted'""",(draft,)).fetchone()
    if not row or not row[2]: return "not_accepted"
    sender,email,mid,created,subject,body,campaign=row
    from .mailhunt_blocks import plain_body
    body=plain_body(body)
    email=normalize_email(email)
    portal=api.portal
    previous=con.execute("SELECT portal,status,lead_id FROM mh_crm_history WHERE draft_id=?",(draft,)).fetchone()
    if previous and previous[1] in ("synced","no_lead","ambiguous"): return previous[1]
    if previous and previous[0] and previous[0]!=portal: return "portal_changed"
    marker="[MailHunt:"+hashlib.sha256((sender.casefold()+"|"+mid).encode()).hexdigest()+"]"
    lead=previous[2] if previous else None
    try:
        if not lead:
            matches=api.call("crm.duplicate.findbycomm",entity_type="LEAD",type="EMAIL",values=[email])
            if matches==[]: matches={}
            if not isinstance(matches,dict) or not isinstance(matches.get("LEAD",[]),list):
                raise ValueError("Unexpected duplicate lookup")
            leads=[]
            for key in sorted(set(int(x) for x in matches.get("LEAD",[]))):
                obj=api.call("crm.lead.get",id=key)
                if not isinstance(obj,dict): raise ValueError("Unexpected lead response")
                if any(normalize_email(v["VALUE"]).casefold()==email.casefold()
                       for v in obj.get("EMAIL",[]) if isinstance(v,dict) and v.get("VALUE")):
                    leads.append(key)
            if not leads:
                mark(con,draft,portal,"no_lead"); return "no_lead"
            if len(leads)!=1:
                mark(con,draft,portal,"ambiguous"); return "ambiguous"
            lead=leads[0]
        comments=api.rows("crm.timeline.comment.list",filter={"ENTITY_ID":lead,"ENTITY_TYPE":"lead"},select=["ID","COMMENT"])
        for c in comments:
            if marker in str(c.get("COMMENT","")):
                mark(con,draft,portal,"synced",lead,positive_id(c["ID"])); return "synced"
        # If a write previously had an uncertain outcome, don't issue another write.
        if previous and previous[1] in ("writing","unknown"):
            return "unknown"
        note=f"MailHunt — маркетинговий лист надіслано (прийнято Gmail)\nДата: {created}\nКому: {email}\nВід: {sender}\nТема: {subject}\nШаблон: {campaign or '—'}\n\n{body}\n\n{marker}"
        # Atomically claim a pending event before making any CRM write.
        # A second sync worker must never send the same comment concurrently.
        with con:
            claimed=con.execute("""UPDATE mh_crm_history SET portal=?,status='writing',lead_id=?,updated_at=?
                WHERE draft_id=? AND status IN ('pending','retry') AND (portal='' OR portal=?)""",
                (portal,lead,now(),draft,portal)).rowcount
        if not claimed: return "unknown"
        try:
            comment=positive_id(api.call("crm.timeline.comment.add",fields={"ENTITY_ID":lead,"ENTITY_TYPE":"lead","COMMENT":note}))
        except Exception:
            mark(con,draft,portal,"unknown",lead); return "unknown"
        mark(con,draft,portal,"synced",lead,comment); return "synced"
    except Exception:
        if previous and previous[1] in ("writing","unknown"): return "unknown"
        with con:
            con.execute("UPDATE mh_crm_history SET status='retry',portal=?,lead_id=?,updated_at=? WHERE draft_id=? AND status IN ('pending','retry')",(portal,lead,now(),draft))
        return "retry"

def sync_pending(con):
    """Process new batch events only; no historical backfill without explicit request."""
    with con:
        init_crm_history(con)
    encrypted=read_setting(con,"bitrix_webhook_dpapi","")
    if not encrypted: return {"not_configured":1}
    api=Bitrix(unseal(encrypted))
    counts={}
    try:
        ids=con.execute("SELECT draft_id FROM mh_crm_history WHERE status IN ('pending','retry','writing','unknown') ORDER BY draft_id LIMIT 100").fetchall()
        for (draft,) in ids:
            status=sync_draft(con,api,draft)
            counts[status]=counts.get(status,0)+1
        return counts
    finally:
        api.session.close()
