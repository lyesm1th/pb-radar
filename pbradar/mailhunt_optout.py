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


def sync_known_subscribers(con,client,stop=None):
    """Refresh previously opted-in or previously contacted addresses, not prospects.
    Persist each confirmed opt-out even if the service later fails.
    """
    addresses=con.execute("""SELECT a.email FROM mh_addresses a
        WHERE NOT EXISTS(SELECT 1 FROM mh_suppression s WHERE s.email=a.email)
        AND ((a.basis='marketing_opt_in' AND length(trim(a.evidence))>0)
             OR EXISTS(SELECT 1 FROM mh_gmail_individual g
                       WHERE g.recipient=a.email COLLATE NOCASE))
        ORDER BY a.email""").fetchall()
    checked=blocked=0
    for (email,) in addresses:
        if stop is not None and stop.is_set():
            return dict(checked=checked,blocked=blocked,complete=False)
        with con:
            blocked+=int(sync_one(con,client,email))
        checked+=1
    return dict(checked=checked,blocked=blocked,complete=True)
