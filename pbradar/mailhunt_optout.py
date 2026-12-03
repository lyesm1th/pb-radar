"""Remote opt-out lookup. No mail delivery or subscriber acquisition."""
from urllib.parse import urlsplit
import requests
import re
from .mailhunt import normalize_email,suppress


class OptoutUnavailable(RuntimeError):
    pass


class OptoutClient:
    def __init__(self,base_url,admin_token,session=None):
        parsed=urlsplit(base_url)
        if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ("","/"):
            raise ValueError("Потрібна HTTPS-адреса сервісу відписок")
        if len(admin_token)<32:
            raise ValueError("Некоректний ключ сервісу відписок")
        self.url=base_url.rstrip("/")
        self.token=admin_token
        self.session=session or requests.Session()

    def close(self):
        self.session.close()

    def blocked(self,email):
        email=normalize_email(email)
        try:
            response=self.session.post(self.url+"/api/check",json={"email":email},
                headers={"Authorization":"Bearer "+self.token},timeout=10,allow_redirects=False)
            if response.status_code!=200:
                raise OptoutUnavailable("Сервіс відписок недоступний")
            data=response.json()
            if type(data.get("suppressed")) is not bool:
                raise OptoutUnavailable("Некоректна відповідь сервісу відписок")
            return data["suppressed"]
        except Exception:
            raise OptoutUnavailable("Не вдалося перевірити відписку") from None

    def unsubscribe_url(self,email):
        try:
            response=self.session.post(self.url+"/api/token",json={"email":normalize_email(email)},
                headers={"Authorization":"Bearer "+self.token},timeout=10,allow_redirects=False)
            if response.status_code!=200: raise ValueError()
            token=response.json().get("token")
            if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token): raise ValueError()
            return self.url+"/u/"+token
        except Exception:
            raise OptoutUnavailable("Не вдалося отримати посилання відписки") from None


def sync_one(con,client,email):
    email=normalize_email(email)
    if client.blocked(email):
        if not con.execute("SELECT 1 FROM mh_suppression WHERE email=?",(email,)).fetchone():
            suppress(con,email,"Відмова через HTTPS")
        return True
    # A remote false never clears a previous local opt-out.
    return bool(con.execute("SELECT 1 FROM mh_suppression WHERE email=?",(email,)).fetchone())
