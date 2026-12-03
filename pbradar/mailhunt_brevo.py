"""Brevo diagnostics; fixed account-owner test message only, no marketing send."""
from __future__ import annotations

import requests
from .mailhunt import normalize_email

BASE_URL = "https://api.brevo.com/v3"


class BrevoError(RuntimeError):
    pass


class BrevoClient:
    def __init__(self, api_key, session=None):
        self._key = api_key.strip()
        if not self._key or any(c.isspace() for c in self._key):
            raise BrevoError("Введіть коректний API-ключ Brevo")
        self._session = session if session is not None else requests.Session()

    def _get(self, path, params=None):
        if path not in ("/account", "/senders", "/senders/domains", "/smtp/statistics/events", "/contacts", "/smtp/blockedContacts"):
            raise BrevoError("Недозволений API-запит")
        try:
            response = self._session.get(BASE_URL + path,
                headers={"api-key": self._key, "Accept": "application/json"},
                params=params, timeout=(5, 12), allow_redirects=False)
        except requests.RequestException:
            raise BrevoError("Не вдалося підключитися до Brevo. Перевірте мережу.") from None
        if response.status_code != 200:
            errors = {401: "API-ключ не прийнято", 403: "Доступ обмежено: перевірте дозволи та авторизовані IP у Brevo",
                      429: "Ліміт API Brevo. Повторіть пізніше"}
            raise BrevoError(errors.get(response.status_code, f"Помилка Brevo HTTP {response.status_code}"))
        try:
            data = response.json()
        except ValueError:
            raise BrevoError("Brevo повернув некоректну відповідь") from None
        if not isinstance(data, dict):
            raise BrevoError("Неочікуваний формат відповіді Brevo")
        return data

    def inspect(self):
        account = self._get("/account")
        result = self._get("/senders")
        senders = result.get("senders", [])
        if not isinstance(senders, list):
            raise BrevoError("Неочікуваний список відправників")
        plans = account.get("plan", [])
        return {
            "email": str(account.get("email") or ""),
            "company": str(account.get("companyName") or ""),
            "plans": [{"type": p.get("type"), "credits": p.get("credits"), "creditsType": p.get("creditsType")}
                      for p in plans if isinstance(p, dict)] if isinstance(plans, list) else [],
            "senders": [{"name": str(s.get("name") or ""), "email": str(s.get("email") or ""),
                         "active": s.get("active") is True}
                        for s in senders if isinstance(s, dict)]
        }

    def domains(self):
        data = self._get("/senders/domains")
        rows = data.get("domains")
        if not isinstance(rows, list):
            raise BrevoError("Не вдалося перевірити домени")
        return [{"domain": str(r.get("domain_name") or "").lower(),
                 "verified": r.get("verified") is True,
                 "authenticated": r.get("authenticated") is True}
                for r in rows if isinstance(r, dict)]

    def test_target(self, sender):
        sender = normalize_email(sender)
        account = self.inspect()
        recipient = normalize_email(account["email"])
        if not any(s["active"] and s["email"].casefold() == sender.casefold()
                   for s in account["senders"]):
            raise BrevoError("Відправник не активований у Brevo")
        domain = sender.rsplit("@", 1)[1]
        if not any(d["domain"] == domain and d["verified"] and d["authenticated"]
                   for d in self.domains()):
            raise BrevoError("Домен відправника не пройшов автентифікацію в Brevo")
        return recipient

    def send_self_test(self, sender, confirmed_recipient, operation_id):
        """One fixed non-promotional message to the Brevo account email, never a lead."""
        recipient = self.test_target(sender)
        if recipient.casefold() != normalize_email(confirmed_recipient).casefold():
            raise BrevoError("Адреса підтвердження не збігається з акаунтом Brevo")
        payload = {"sender": {"email": normalize_email(sender)}, "to": [{"email": recipient}],
                   "subject": "MailHunt: тест підключення",
                   "htmlContent": "<html><body><p>Тест поштового підключення MailHunt. Реклами немає.</p></body></html>",
                   "headers": {"IdempotencyKey": operation_id}}
        try:
            response = self._session.post(BASE_URL + "/smtp/email", json=payload,
                headers={"api-key": self._key, "Accept": "application/json"},
                timeout=(5,20), allow_redirects=False)
        except requests.RequestException:
            raise BrevoError("Результат невідомий. Перевірте журнал Brevo; не повторюйте автоматично.") from None
        if response.status_code != 201:
            raise BrevoError(f"Тест не підтверджено (HTTP {response.status_code}). Перевірте журнал Brevo.")
        try:
            message_id = response.json().get("messageId")
            if not isinstance(message_id, str) or not message_id:
                raise ValueError()
        except (ValueError, AttributeError):
            raise BrevoError("Brevo не повернув ID. Перевірте журнал; не повторюйте автоматично.") from None
        return message_id

    def test_events(self, message_id, recipient):
        data = self._get("/smtp/statistics/events", {"messageId":message_id,"email":normalize_email(recipient),"limit":100,"days":30})
        events = data.get("events", [])
        if not isinstance(events,list):
            raise BrevoError("Неочікуваний формат журналу Brevo")
        return [{"event":str(e.get("event") or ""), "date":str(e.get("date") or "")}
                for e in events if isinstance(e,dict) and e.get("messageId") == message_id
                and str(e.get("email") or "").casefold() == recipient.casefold()]

    def _contact_pages(self, path, limit):
        offset = 0
        for _ in range(500):
            data = self._get(path, {"limit":limit,"offset":offset,"sort":"asc"})
            rows = data.get("contacts")
            count = data.get("count")
            if not isinstance(rows,list) or not isinstance(count,int) or count < 0:
                raise BrevoError("Неповна відповідь стоп-листа Brevo")
            if any(not isinstance(row,dict) for row in rows):
                raise BrevoError("Некоректний запис стоп-листа Brevo")
            yield from rows
            offset += len(rows)
            if offset >= count:
                return
            if not rows:
                break
        raise BrevoError("Не вдалося отримати повний стоп-лист Brevo")

    def suppression_snapshot(self):
        """Read provider blocks; never change remote subscriptions or infer opt-in."""
        blocked = {}
        for path,limit in (("/contacts",1000),("/smtp/blockedContacts",100)):
            for row in self._contact_pages(path,limit):
                if path == "/contacts" and row.get("emailBlacklisted") is not True:
                    continue
                try:
                    address = normalize_email(str(row.get("email") or ""))
                except ValueError:
                    continue
                blocked[address.casefold()] = "Brevo: маркетингове блокування" if path == "/contacts" else "Brevo: транзакційне блокування"
        return blocked

    def close(self):
        self._session.close()
        self._key = ""
