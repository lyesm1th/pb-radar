"""Public business role mailboxes on already known company websites.
Discovery does not record permission, create campaigns or send messages.
"""
import re
from urllib.parse import urlsplit,urljoin,unquote
from .mailhunt import normalize_email,now

ROLE=re.compile(r"^(?:info|office|contact|contacts|kontakt|sales|service|support|reception|admin|mail|hello|commercial|commerce|marketing|zakaz|order|orders|pryimalnia|priemnaya|sekretar)(?:[._-][a-z0-9]{1,12})?$",re.I)
SHARED={"facebook.com","instagram.com","linkedin.com","t.me","youtube.com","linktr.ee","sites.google.com","lun.ua","prozorro.gov.ua","prom.ua","olx.ua","google.com"}
EMAIL_RE=re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_\`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
def host(url):
    try:
        p=urlsplit(url)
        if p.scheme not in ("https","http") or p.username or p.password: return ""
        return (p.hostname or "").lower().removeprefix("www.")
    except ValueError: return ""

def official_host(url):
    h=host(url)
    return h if h and not any(h==s or h.endswith("."+s) for s in SHARED) else ""

def role_address(raw,domain):
    try: email=normalize_email(raw.strip())
    except (ValueError,AttributeError): return ""
    local,actual=email.rsplit("@",1)
    if actual!=domain or not ROLE.fullmatch(local): return ""
    return email

def read_business_emails(url,reader):
    domain=official_host(url)
    if not domain: return {},False
    pages=[url]; seen=set(); found={}; accessible=False
    for target in pages:
        if target in seen: continue
        seen.add(target)
        response=reader.get(target)
        if not response: continue
        actual,soup=response
        if host(actual)!=domain: continue
        accessible=True
        for a in soup.select("a[href^='mailto:']"):
            value=unquote(a.get("href","")[7:].split("?",1)[0])
            for candidate in EMAIL_RE.findall(value):
                email=role_address(candidate,domain)
                if email: found.setdefault(email,actual)
        for bad in soup(["script","style","svg","noscript"]): bad.decompose()
        for candidate in EMAIL_RE.findall(soup.get_text(" ",strip=True)[:150000]):
            email=role_address(candidate,domain)
            if email: found.setdefault(email,actual)
        for link in soup.find_all("a",href=True):
            if len(pages)>=4: break
            label=(link.get_text(" ",strip=True)+" "+link["href"]).casefold()
            if not any(k in label for k in ("контакт","contact","kontakt","про нас","about","реквізит")): continue
            nxt=urljoin(actual,link["href"]).split("#",1)[0]
            if host(nxt)==domain and not urlsplit(nxt).query and nxt not in pages: pages.append(nxt)
    return found,accessible

def init_business_emails(con):
    con.execute("""CREATE TABLE IF NOT EXISTS radar_business_emails(
        company_id INTEGER NOT NULL, email TEXT COLLATE NOCASE NOT NULL, source TEXT NOT NULL,
        checked_at TEXT NOT NULL, PRIMARY KEY(company_id,email))""")
    con.execute("""CREATE TABLE IF NOT EXISTS radar_email_checks(
        company_id INTEGER PRIMARY KEY, website TEXT NOT NULL, checked_at TEXT NOT NULL)""")

def store_business_emails(con,company_id,website,found,accessible):
    if not accessible: return
    init_business_emails(con)
    con.execute("DELETE FROM radar_business_emails WHERE company_id=?",(company_id,))
    con.executemany("INSERT INTO radar_business_emails VALUES(?,?,?,?)",
        [(company_id,email,source,now()) for email,source in found.items()])
    con.execute("INSERT OR REPLACE INTO radar_email_checks VALUES(?,?,?)",(company_id,website,now()))

def scan_business_emails(connect,reader,rows,cancel=None,progress=None):
    from contextlib import closing
    from datetime import datetime,timezone,timedelta
    unique={r["company_id"]:r for r in rows if official_host(r.get("website") or "")}
    scanned=found=0
    cutoff=(datetime.now(timezone.utc)-timedelta(days=7)).isoformat(timespec="seconds")
    cache={}
    with closing(connect()) as con:
        with con: init_business_emails(con)
        for cid,r in unique.items():
            if cancel is not None and cancel.is_set(): break
            website=r["website"]
            checked=con.execute("SELECT 1 FROM radar_email_checks WHERE company_id=? AND website=? AND checked_at>=?",(cid,website,cutoff)).fetchone()
            if checked: continue
            if website not in cache:
                cache[website]=read_business_emails(website,reader)
            emails,accessible=cache[website]
            with con: store_business_emails(con,cid,website,emails,accessible)
            scanned+=1; found+=len(emails)
            if progress: progress(f"Email: перевірено {scanned} сайтів · адрес {found}")
    return scanned,found
