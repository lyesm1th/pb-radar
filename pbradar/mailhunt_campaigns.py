"""Local campaign planning only. No delivery or external upload."""
from .mailhunt import campaign_preview, eligible, now


def init_campaigns(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_campaigns (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, subject TEXT NOT NULL,
        body TEXT NOT NULL, company_filter TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mh_campaign_recipients (
        campaign_id INTEGER NOT NULL, email TEXT NOT NULL COLLATE NOCASE,
        PRIMARY KEY(campaign_id,email)
    );
    """)


def save_campaign(con, name, subject, body, company_filter=""):
    if not all(x.strip() for x in (name, subject, body)) or "\n" in subject or "\r" in subject:
        raise ValueError("Заповніть назву, тему та текст кампанії")
    addresses = campaign_preview(con, company_filter)["eligible"]
    if not addresses:
        raise ValueError("Немає контактів із підтвердженою згодою на маркетинг")
    cursor = con.execute("""INSERT INTO mh_campaigns(name,subject,body,company_filter,created_at)
        VALUES(?,?,?,?,?)""", (name.strip(), subject.strip(), body.strip(), company_filter.strip(), now()))
    campaign_id = cursor.lastrowid
    con.executemany("INSERT INTO mh_campaign_recipients VALUES(?,?)",
                    [(campaign_id, email) for email, _ in addresses])
    return campaign_id, len(addresses)


def campaign_status(con, campaign_id):
    rows = con.execute("SELECT email FROM mh_campaign_recipients WHERE campaign_id=? ORDER BY email",
                       (campaign_id,)).fetchall()
    active = [row[0] for row in rows if eligible(con, row[0], marketing=True)]
    return {"total": len(rows), "eligible": len(active), "excluded": len(rows)-len(active)}
