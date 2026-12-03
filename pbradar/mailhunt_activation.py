"""Provider-native scheduling, gated by explicit operator approval and matching audience.

No contact uploads, blacklist changes or transactional marketing.
"""
from datetime import datetime, timezone
import hashlib
import json

import requests

from .mailhunt import eligible, normalize_email, now
from .mailhunt_campaigns import get_campaign
from .mailhunt_brevo import BASE_URL, BrevoError
from .mailhunt_marketing import marketing_payload


def approved_addresses(con,campaign_id):
    rows=con.execute("SELECT email FROM mh_campaign_recipients WHERE campaign_id=?",(campaign_id,)).fetchall()
    return {normalize_email(r[0]).casefold() for r in rows if eligible(con,r[0],marketing=True)}


def list_members(api,list_id):
    if type(list_id) is not int or list_id <= 0:
        raise ValueError("Вкажіть ID окремого списку Brevo")
    offset=0
    addresses=set()
    for _ in range(100):
        try:
            response=api._session.get(BASE_URL+f"/contacts/lists/{list_id}/contacts",
                params={"limit":500,"offset":offset,"sort":"asc"},
                headers={"api-key":api._key,"Accept":"application/json"},
                timeout=(5,20),allow_redirects=False)
            if response.status_code != 200:
                raise BrevoError(f"Список недоступний (HTTP {response.status_code})")
            data=response.json()
            rows=data.get("contacts")
            count=data.get("count")
            if not isinstance(rows,list) or type(count) is not int or count < 0:
                raise ValueError()
            for row in rows:
                if row.get("emailBlacklisted") is not False:
                    raise BrevoError("У списку є заблокований або неперевірений контакт")
                address=normalize_email(row["email"]).casefold()
                if address in addresses:
                    raise ValueError()
                addresses.add(address)
            offset += len(rows)
            if offset == count:
                return addresses
            if not rows or offset > count:
                raise ValueError()
        except (requests.RequestException,ValueError,AttributeError,KeyError,TypeError):
            raise BrevoError("Не вдалося повністю перевірити склад списку Brevo") from None
    raise BrevoError("Список завеликий для повної перевірки")


def activation_payload(con,campaign_id,api,list_id,sender,reply,organization):
    campaign=get_campaign(con,campaign_id)
    sender=normalize_email(sender)
    planned=campaign["scheduled_utc"]
    if not planned or datetime.fromisoformat(planned) <= datetime.now(timezone.utc):
        raise ValueError("Вкажіть майбутній час кампанії")
    audience=approved_addresses(con,campaign_id)
    if not audience or len(audience)>300:
        raise ValueError("Для початкового безкоштовного режиму потрібно 1–300 підтверджених адрес")
    recipient=api.test_target(sender)
    test=con.execute("""SELECT 1 FROM mh_self_tests t JOIN mh_self_test_events e ON e.operation_id=t.operation_id
        WHERE t.sender=? COLLATE NOCASE AND t.recipient=? COLLATE NOCASE AND t.status='accepted'
        AND lower(e.event)='delivered' LIMIT 1""",(sender,recipient)).fetchone()
    if not test:
        raise ValueError("Спочатку підтвердьте доставлення тесту з цього відправника")
    if audience.intersection(api.suppression_snapshot()):
        raise ValueError("Є адреси у стоп-листі Brevo. Синхронізуйте та перевірте кампанію")
    if list_members(api,list_id) != audience:
        raise ValueError("Склад окремого списку Brevo має точно збігатися з дозволеною аудиторією")
    payload=marketing_payload(campaign,sender,reply,organization)
    payload.update(recipients={"listIds":[list_id]},scheduledAt=planned)
    return payload,audience


def init_activation(con):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_activations (
        campaign_id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL,
        status TEXT NOT NULL, remote_id INTEGER, created_at TEXT NOT NULL
    );
    """)


def schedule_campaign(con,campaign_id,api,list_id,sender,reply,organization,confirmed_campaign,confirmed_audience):
    """Create one scheduled campaign after the user approved this exact plan and audience.
    No automatic retry after a possibly accepted request.
    """
    if con.execute("SELECT 1 FROM mh_activations WHERE campaign_id=?",(campaign_id,)).fetchone():
        raise ValueError("Цей план уже передано або результат невідомий. Перевірте журнал Brevo")
    payload,audience=activation_payload(con,campaign_id,api,list_id,sender,reply,organization)
    if audience!=confirmed_audience or get_campaign(con,campaign_id)!=confirmed_campaign:
        raise ValueError("План або аудиторія змінилися після підтвердження")
    fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    con.execute("BEGIN IMMEDIATE")
    try:
        if approved_addresses(con,campaign_id)!=audience or get_campaign(con,campaign_id)!=confirmed_campaign:
            raise ValueError("План змінився. Підтвердьте повторно")
        con.execute("INSERT INTO mh_activations VALUES(?,?,'pending',NULL,?)",(campaign_id,fingerprint,now()))
        con.commit()
    except Exception:
        con.rollback()
        raise
    try:
        response=api._session.post(BASE_URL+"/emailCampaigns",json=payload,
            headers={"api-key":api._key,"Accept":"application/json"},
            timeout=(5,20),allow_redirects=False)
        if response.status_code!=201:
            raise BrevoError(f"Планування не підтверджено (HTTP {response.status_code})")
        remote=response.json().get("id")
        if type(remote) is not int or remote<=0:
            raise ValueError()
    except Exception:
        with con:
            con.execute("UPDATE mh_activations SET status='unknown' WHERE campaign_id=?",(campaign_id,))
        raise BrevoError("Результат планування невідомий. Не повторюйте, перевірте Brevo") from None
    with con:
        con.execute("UPDATE mh_activations SET status='accepted',remote_id=? WHERE campaign_id=?",(remote,campaign_id))
    return remote


def cancel_campaign(con,api,campaign_id):
    row=con.execute("SELECT remote_id,status FROM mh_activations WHERE campaign_id=?",(campaign_id,)).fetchone()
    if not row or not row[0] or row[1] not in ("accepted","cancel_unknown"):
        raise ValueError("Немає активованої кампанії з відомим ID")
    remote=row[0]
    with con:
        con.execute("UPDATE mh_activations SET status='cancel_unknown' WHERE campaign_id=?",(campaign_id,))
    try:
        response=api._session.put(BASE_URL+f"/emailCampaigns/{remote}/status",
            json={"status":"cancel"},headers={"api-key":api._key,"Accept":"application/json"},
            timeout=(5,20),allow_redirects=False)
        if response.status_code!=204:
            raise ValueError()
    except Exception:
        raise BrevoError("Скасування не підтверджено. Негайно перевірте статус у Brevo.") from None
    with con:
        con.execute("UPDATE mh_activations SET status='cancelled' WHERE campaign_id=?",(campaign_id,))
    return remote
