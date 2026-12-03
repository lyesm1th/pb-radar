"""Windows user-bound encryption for Brevo credentials; no plaintext fallback."""
import base64

from .bitrix_sync import _dpapi

SETTING = "mailhunt_brevo_key_dpapi_v1"


def seal_key(key):
    key = key.strip()
    if not key or any(c.isspace() for c in key):
        raise ValueError("Некоректний API-ключ")
    return base64.b64encode(_dpapi(b"MailHunt:Brevo:v1\x00" + key.encode("utf-8"))).decode("ascii")


def unseal_key(value):
    try:
        raw = _dpapi(base64.b64decode(value, validate=True), True)
        prefix = b"MailHunt:Brevo:v1\x00"
        if not raw.startswith(prefix):
            raise ValueError()
        key = raw[len(prefix):].decode("utf-8")
        if not key or any(c.isspace() for c in key):
            raise ValueError()
        return key
    except Exception:
        raise ValueError("Не вдалося відкрити ключ Brevo. Введіть його заново.") from None
