"""Open public business contact sources for an individual selected company.
No scraping, address collection, automatic subscriptions or outbound mail.
"""
from urllib.parse import urlencode,urlsplit

def public_source(value):
    value=value.strip()
    try:
        parts=urlsplit(value)
        if parts.scheme not in ("https","http") or not parts.hostname or parts.username or parts.password:
            return ""
        if "/rest/" in parts.path.lower() or parts.query or parts.fragment:
            return ""
        return value
    except ValueError:
        return ""

def company_search_url(name):
    name=name.strip()
    if not name:
        raise ValueError("Спочатку виберіть компанію")
    return "https://www.google.com/search?"+urlencode({"q":name+" офіційний сайт контакти"})
