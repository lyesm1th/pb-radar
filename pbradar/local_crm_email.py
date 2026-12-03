"""Cross-reference existing local CRM records, never acquire external email addresses."""
import json
from collections import defaultdict
from .core import parse_ua_phones
from .mailhunt import normalize_email,eligible,now

def name_key(value):
    return " ".join(str(value or "").casefold().split())

def local_email_index(con):
    index=defaultdict(set)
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
    return sorted(index.get((row.get("phone"),name_key(row.get("name"))),()),key=str.casefold)

def queue_known_addresses(con,emails):
    """Only existing, documented opt-in contacts enter the mail queue automatically."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mh_work_email'").fetchone():
        return 0
    count=0
    for email in emails:
        if eligible(con,email,marketing=True):
            count+=con.execute("INSERT OR IGNORE INTO mh_work_email VALUES(?,?)",(email,now())).rowcount
    return count
