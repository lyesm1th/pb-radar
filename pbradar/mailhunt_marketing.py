"""Provider marketing draft integration; deliberately never starts a campaign.

Only an explicitly approved local plan may be exported. The remote draft is
created without recipients or schedule; adding recipients and activation are
separate integration gates. Transactional API must not be used for marketing.
"""
import hashlib
import json
import re
from html import escape

import requests

from .mailhunt import normalize_email, now
from .mailhunt_campaigns import get_campaign, campaign_status
from .mailhunt_brevo import BrevoError, BASE_URL


def marketing_payload(campaign, sender, reply_to, organization):
    sender = normalize_email(sender)
    reply_to = normalize_email(reply_to)
    organization = organization.strip()
    if not organization:
        raise ValueError("Вкажіть юридичну назву та контактні дані відправника")
    def literal(value):
        # Prevent template injection via editor text.
        return escape(value).replace("{","&#123;").replace("}","&#125;")
    body = literal(campaign["body"]).replace("\n","<br>")
    button = ""
    if campaign.get("cta_url"):
        button = '<p><a style="background:#dc2934;color:white;padding:12px 20px;text-decoration:none" href="' + literal(campaign["cta_url"]) + '">' + literal(campaign["cta_label"]) + '</a></p>'
    html = ('<!doctype html><html lang="uk"><meta charset="utf-8"><body style="font-family:Arial;color:#202020">'
            '<table role="presentation" width="100%"><tr><td align="center"><table role="presentation" width="600" style="max-width:100%"><tr><td>'
            '<h1 style="font-size:24px;color:#202020">' + literal(campaign["subject"]) +
            '</h1><p>' + body + '</p>' + button + '<hr><p style="font-size:12px">' +
            literal(organization).replace("\n","<br>") +
            '</p><p><a href="{{ unsubscribe }}">Відписатися від розсилки</a></p></td></tr></table></td></tr></table></body></html>')
    if len(html.encode("utf-8")) >= 1_000_000:
        raise ValueError("HTML перевищує ліміт Brevo")
    subject = campaign["subject"]
    if "{" in subject or "}" in subject or "\r" in subject or "\n" in subject:
        raise ValueError("Тема не може містити шаблонні команди або переноси рядків")
    return {"name":campaign["name"],"sender":{"email":sender},"replyTo":reply_to,
            "subject":subject,"htmlContent":html}


def init_exports(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_marketing_exports (
        id INTEGER PRIMARY KEY, campaign_id INTEGER NOT NULL, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL, remote_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        UNIQUE(campaign_id,fingerprint)
    );
    """)


def reserve_export(con,campaign_id,payload,expected_campaign):
    con.execute("BEGIN IMMEDIATE")
    try:
        if get_campaign(con,campaign_id) != expected_campaign:
            raise ValueError("Кампанія змінилася. Відкрийте її повторно.")
        if not campaign_status(con,campaign_id)["eligible"]:
            raise ValueError("Немає одержувачів із підтвердженою згодою")
        if con.execute("SELECT 1 FROM mh_marketing_exports WHERE campaign_id=? AND status IN ('pending','unknown')",
                       (campaign_id,)).fetchone():
            raise ValueError("Є неперевірений результат створення чернетки. Перевірте Brevo.")
        fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if con.execute("SELECT 1 FROM mh_marketing_exports WHERE campaign_id=? AND fingerprint=?",
                       (campaign_id,fingerprint)).fetchone():
            raise ValueError("Цю версію чернетки вже експортували")
        cursor = con.execute("INSERT INTO mh_marketing_exports(campaign_id,fingerprint,status,created_at,updated_at) VALUES(?,?,'pending',?,?)",
                             (campaign_id,fingerprint,now(),now()))
        export_id = cursor.lastrowid
        con.commit()
        return export_id
    except Exception:
        con.rollback()
        raise


def finish_export(con,export_id,remote_id=None):
    con.execute("UPDATE mh_marketing_exports SET status=?,remote_id=?,updated_at=? WHERE id=? AND status='pending'",
                ("created" if remote_id else "unknown",remote_id,now(),export_id))


def create_remote_draft(api,payload):
    # Construct an allowlisted payload rather than trusting arbitrary UI keys.
    if set(payload) != {"name","sender","replyTo","subject","htmlContent"}:
        raise ValueError("Дозволено лише чернетку без одержувачів і розкладу")
    api.test_target(payload["sender"]["email"])
    try:
        response = api._session.post(BASE_URL+"/emailCampaigns",json=payload,
            headers={"api-key":api._key,"Accept":"application/json"},
            timeout=(5,20),allow_redirects=False)
        if response.status_code != 201:
            raise BrevoError(f"Створення чернетки не підтверджено (HTTP {response.status_code}). Перевірте Brevo.")
        remote_id = response.json().get("id")
        if type(remote_id) is not int or remote_id <= 0:
            raise ValueError()
        return remote_id
    except (requests.RequestException,ValueError,AttributeError):
        raise BrevoError("Результат створення чернетки невідомий. Не повторюйте автоматично.") from None


def campaign_report(api,remote_id):
    if type(remote_id) is not int or remote_id <= 0:
        raise ValueError("Некоректний ID кампанії")
    try:
        response = api._session.get(BASE_URL+f"/emailCampaigns/{remote_id}",
            params={"statistics":"globalStats","excludeHtmlContent":"true"},
            headers={"api-key":api._key,"Accept":"application/json"},
            timeout=(5,20),allow_redirects=False)
        if response.status_code != 200:
            raise BrevoError(f"Звіт недоступний (HTTP {response.status_code})")
        data = response.json()
        if data.get("id") != remote_id:
            raise ValueError()
        stats = data.get("statistics",{}).get("globalStats",{})
        return {"status":str(data.get("status") or "unknown"),
                **{key:stats.get(key) if type(stats.get(key)) in (int,float) else None
                   for key in ("sent","delivered","uniqueViews","uniqueClicks","hardBounces",
                               "softBounces","unsubscriptions","complaints")}}
    except (requests.RequestException,ValueError,AttributeError,TypeError):
        raise BrevoError("Не вдалося отримати підтверджений звіт Brevo") from None
