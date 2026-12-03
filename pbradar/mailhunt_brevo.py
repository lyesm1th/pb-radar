"""Read-only Brevo integration. No send or contact-upload endpoints."""
from __future__ import annotations

import requests

BASE_URL = "https://api.brevo.com/v3"


class BrevoError(RuntimeError):
    pass


class BrevoClient:
    def __init__(self, api_key, session=None):
        self._key = api_key.strip()
        if not self._key or any(c.isspace() for c in self._key):
            raise BrevoError("Введіть коректний API-ключ Brevo")
        self._session = session if session is not None else requests.Session()

    def _get(self, path):
        if path not in ("/account", "/senders"):
            raise BrevoError("Недозволений API-запит")
        try:
            response = self._session.get(BASE_URL + path,
                headers={"api-key": self._key, "Accept": "application/json"},
                timeout=(5, 12), allow_redirects=False)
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

    def close(self):
        self._session.close()
        self._key = ""
