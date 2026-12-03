"""Local-only queue preparation; never performs outbound operations."""
import hashlib
import json
from .mailhunt import eligible, normalize_email, now, suppress
from .mailhunt_campaigns import get_campaign


def init_queue(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_queue (
        campaign_id INTEGER NOT NULL, email TEXT NOT NULL COLLATE NOCASE,
        fingerprint TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL,
        PRIMARY KEY(campaign_id,email)
    );
    CREATE TABLE IF NOT EXISTS mh_suppression_sync (
        id INTEGER PRIMARY KEY, matched INTEGER NOT NULL, created_at TEXT NOT NULL
    );
    """)


def merge_suppression(con, snapshot):
    matched = 0
    for address, reason in snapshot.items():
        address = normalize_email(address)
        if not con.execute("SELECT 1 FROM mh_addresses WHERE email=?", (address,)).fetchone():
            continue
        if not con.execute("SELECT 1 FROM mh_suppression WHERE email=?", (address,)).fetchone():
            suppress(con, address, reason)
            matched += 1
    con.execute("INSERT INTO mh_suppression_sync(matched,created_at) VALUES(?,?)", (matched,now()))
    return matched


def prepare_queue(con, campaign_id):
    """Idempotent dry run; every address is rechecked, nothing is sendable."""
    campaign = get_campaign(con,campaign_id)
    fingerprint = hashlib.sha256(json.dumps(campaign,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    rows = con.execute("SELECT email FROM mh_campaign_recipients WHERE campaign_id=?",
                       (campaign_id,)).fetchall()
    counts = {"prepared":0,"excluded":0}
    for (email,) in rows:
        state = "prepared" if eligible(con,email,marketing=True) else "excluded"
        con.execute("""INSERT INTO mh_queue(campaign_id,email,fingerprint,state,updated_at)
                    VALUES(?,?,?,?,?) ON CONFLICT(campaign_id,email) DO UPDATE SET
                    fingerprint=excluded.fingerprint,state=excluded.state,updated_at=excluded.updated_at
                    WHERE mh_queue.fingerprint<>excluded.fingerprint OR mh_queue.state<>excluded.state""",
                    (campaign_id,email,fingerprint,state,now()))
        counts[state] += 1
    return counts
