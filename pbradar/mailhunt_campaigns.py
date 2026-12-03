"""Local campaign planning only. No delivery or external upload."""
from .mailhunt import campaign_preview, eligible, now
from datetime import datetime, timezone
from html import escape
from urllib.parse import urlsplit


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
    CREATE TABLE IF NOT EXISTS mh_campaign_details (
        campaign_id INTEGER PRIMARY KEY, cta_label TEXT NOT NULL DEFAULT '',
        cta_url TEXT NOT NULL DEFAULT '', scheduled_utc TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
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


def get_campaign(con, campaign_id):
    row = con.execute("""SELECT c.name,c.subject,c.body,c.company_filter,
        COALESCE(d.cta_label,''),COALESCE(d.cta_url,''),COALESCE(d.scheduled_utc,'')
        FROM mh_campaigns c LEFT JOIN mh_campaign_details d
        ON c.id=d.campaign_id WHERE c.id=?""", (campaign_id,)).fetchone()
    if row is None:
        raise ValueError("Кампанію не знайдено")
    return dict(zip(("name","subject","body","company_filter","cta_label","cta_url",
                     "scheduled_utc"), row))


def save_details(con, campaign_id, name, subject, body, cta_label="", cta_url="", scheduled=""):
    get_campaign(con, campaign_id)
    if not all(x.strip() for x in (name,subject,body)) or any(x in subject for x in ("\r","\n")):
        raise ValueError("Заповніть назву, тему та текст")
    cta_label, cta_url = cta_label.strip(), cta_url.strip()
    if bool(cta_label) != bool(cta_url):
        raise ValueError("Для кнопки необхідні назва та посилання")
    if cta_url:
        p = urlsplit(cta_url)
        if (p.scheme != "https" or p.hostname not in ("wisniowski.pl.ua", "www.wisniowski.pl.ua")
                or p.username or p.password or p.port not in (None,443) or any(c.isspace() for c in cta_url)):
            raise ValueError("Посилання має вести на офіційний HTTPS-сайт")
    scheduled_utc = ""
    if scheduled.strip():
        try:
            value = datetime.fromisoformat(scheduled.strip())
            if value.utcoffset() is None:
                raise ValueError()
            scheduled_utc = value.astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            raise ValueError("Вкажіть дату з часовим поясом, наприклад 2026-12-10T10:00+02:00") from None
    con.execute("UPDATE mh_campaigns SET name=?,subject=?,body=? WHERE id=?",
                (name.strip(),subject.strip(),body.strip(),campaign_id))
    con.execute("""INSERT INTO mh_campaign_details(campaign_id,cta_label,cta_url,scheduled_utc,updated_at)
        VALUES(?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET cta_label=excluded.cta_label,
        cta_url=excluded.cta_url,scheduled_utc=excluded.scheduled_utc,updated_at=excluded.updated_at""",
        (campaign_id,cta_label,cta_url,scheduled_utc,now()))


def preview_html(campaign):
    """Escaped, static local preview. No remote images, scripts or live unsubscribe URLs."""
    heading = escape(campaign["subject"])
    paragraphs = escape(campaign["body"]).replace("\n", "<br>")
    cta = ""
    if campaign.get("cta_url"):
        cta = '<p style="padding:12px;background:#dc2934;color:white;display:inline-block">' + escape(campaign["cta_label"]) + '</p><p>' + escape(campaign["cta_url"]) + '</p>'
    return ('<!doctype html><html lang="uk"><meta charset="utf-8"><title>MailHunt preview</title>'
            '<body style="font-family:Arial;background:#eee;padding:24px"><main style="max-width:640px;margin:auto;background:white;padding:24px">'
            '<p style="color:#dc2934;font-weight:bold">WIŚNIOWSKI | Попередній перегляд</p><h1>' + heading +
            '</h1><p>' + paragraphs + '</p>' + cta +
            '<hr><p>Відписка: посилання буде створене поштовим провайдером. Не для відправлення.</p></main></body></html>')


def readiness(con, campaign_id, current_time=None):
    campaign = get_campaign(con,campaign_id)
    status = campaign_status(con,campaign_id)
    clock = current_time or now()
    planned = campaign["scheduled_utc"]
    return dict(status, scheduled_utc=planned, due=bool(planned and planned <= clock),
                delivery_enabled=False, blockers=["Реальне відправлення вимкнено",
                    "Потрібен підтверджений відправник та перевірка відписок"] +
                    (["Немає дозволених адрес"] if not status["eligible"] else []))
