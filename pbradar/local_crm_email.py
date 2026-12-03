"""Cross-reference existing local CRM records, never acquire external email addresses."""
import json
from collections import defaultdict
from .core import parse_ua_phones
from .mailhunt import normalize_email,eligible,now,save_address
from .business_email import official_host

def name_key(value):
    return " ".join(str(value or "").casefold().split())

def local_email_index(con):
    index=defaultdict(set)
    if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='radar_business_emails'").fetchone():
        for cid,email in con.execute("SELECT e.company_id,e.email FROM radar_business_emails e JOIN companies c ON c.id=e.company_id JOIN radar_email_checks k ON k.company_id=e.company_id AND k.website=c.website"):
            index[("company_id",cid)].add(email)
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mh_crm_clients'").fetchone():
        return index
    for (payload,) in con.execute("SELECT payload FROM mh_crm_clients"):
        try:
            row=json.loads(payload)
            email=normalize_email(row["email"])
            company=name_key(row.get("company") or (row.get("title") if row.get("kind")=="company" else ""))
            if not company: continue
            for phone in parse_ua_phones(" ".join(row.get("phones") or [])):
                index[(phone,company)].add(email)
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
    return index

def emails_for(row,index):
    return sorted(set(index.get((row.get("phone"),name_key(row.get("name"))),())) | set(index.get(("company_id",row.get("company_id")),())),key=str.casefold)

def queue_known_addresses(con,emails):
    """Only existing, documented opt-in contacts enter the mail queue automatically."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mh_work_email'").fetchone():
        return 0
    count=0
    for email in emails:
        if eligible(con,email,marketing=True):
            count+=con.execute("INSERT OR IGNORE INTO mh_work_email VALUES(?,?)",(email,now())).rowcount
    return count


def queue_discovered_for_review(con,row):
    """New public addresses are work items for phone-based consent review only."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='radar_business_emails'").fetchone():
        return 0
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mh_work_email'").fetchone():
        from .mailhunt_workflow import init_workflow
        init_workflow(con)
    # Core schema is initialized before the transaction in the UI.
    count=0
    for email,source in con.execute("""SELECT e.email,e.source FROM radar_business_emails e
            JOIN radar_email_checks k ON k.company_id=e.company_id
            JOIN companies c ON c.id=e.company_id AND c.website=k.website
            WHERE e.company_id=?""",(row["company_id"],)).fetchall():
        address=save_address(con,email,row["name"],source)
        count+=con.execute("INSERT OR IGNORE INTO mh_work_email VALUES(?,?)",(address,now())).rowcount
    return count
