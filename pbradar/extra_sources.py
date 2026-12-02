"""Additional public B2B sources. Scope extraction to each business, not site support."""
from __future__ import annotations
import io
import json
import re
from urllib.parse import urljoin, urlsplit, parse_qs
import requests
from .core import classify, parse_ua_phones, normalize_url, REGIONS
from .discovery import USER_AGENT, public_target

BUDMAPA = "https://budmapa.com.ua/katalog/"
BUD_CITIES = "https://budmapa.com.ua/mista/"
RABOTNIKI = "https://www.rabotniki.ua/uk/catalog"
KYIVBUILD = "https://kyivbuild.com.ua/visitors/exhib-list"
PARKS = "https://data.gov.ua/dataset/8206ed0c-5911-4b88-9c7f-56c6fcd08660"
PARK_API = "https://data.gov.ua/api/3/action/package_show?id=8206ed0c-5911-4b88-9c7f-56c6fcd08660"

BUD_TOPICS = {
    "budivnytstvo-budynkiv": {"Будівельні компанії", "Підрядники приватного будівництва"},
    "karkasni-budynky": {"Будівельні компанії", "Підрядники приватного будівництва"},
    "henpidriad": {"Генпідрядні організації"},
    "komertsiine-budivnytstvo": {"Будівельні компанії", "Промислове будівництво"},
    "remont-kvartyr": {"Монтажні організації"},
    "uteplennia-fasadu": {"Монтажні організації"},
    "pokrivelni-roboty": {"Монтажні організації"},
    "fundament": {"Будівельні компанії"},
}
RAB_TOPICS = {
    "автоматичні та гаражні ворота": "Монтажні організації",
    "ворота і хвіртки": "Монтажні організації",
    "паркан з сітки": "Монтажні організації",
    "будівництво будинку": "Підрядники приватного будівництва",
    "проектування будівель і споруд": "Проєктні організації",
    "інженерне проектування": "Проєктні організації",
    "дизайн інтер'єру": "Дизайнери інтер'єру",
    "ландшафтний дизайн": "Ландшафтні дизайнери",
    "металоконструкція": "Металоконструкції",
    "системи пожежогасіння": "Протипожежні системи",
}
PARK_CATEGORIES = {"Промислове будівництво", "Будівництво складів"}

def local_link(base, href, host):
    url = urljoin(base, href or "")
    p = urlsplit(url)
    return p._replace(fragment="").geturl() if p.scheme == "https" and p.hostname == host else ""

def explicit_site(soup, blocked):
    """Use an explicitly labelled official site, not ads or social/profile links."""
    urls = set()
    for a in soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True).casefold()
        if label not in {"сайт", "вебсайт", "веб-сайт", "офіційний сайт", "сайт компанії"}:
            continue
        target = normalize_url(a["href"]) if a["href"].startswith(("http://","https://")) else ""
        host = urlsplit(target).hostname or ""
        if target and not any(host == b or host.endswith("." + b) for b in blocked):
            urls.add(target)
    return next(iter(urls)) if len(urls)==1 else ""

def bud_profiles(soup, url, region_from_text):
    seen=set()
    for a in soup.select("h2 a[href],h3 a[href],h4 a[href]"):
        link=local_link(url,a["href"],"budmapa.com.ua")
        parts=urlsplit(link).path.strip("/").split("/")
        if len(parts)!=3 or parts[0] not in BUD_TOPICS or link in seen:
            continue
        name=a.get_text(" ",strip=True)
        if not name:
            continue
        # Use the city adjacent to this business, never the entire catalog text.
        for parent in a.parents:
            if parent.name in {"body","html"}:
                break
            profiles={local_link(url,x["href"],"budmapa.com.ua") for x in parent.select("h2 a[href],h3 a[href],h4 a[href]")}
            if len(profiles-{""})>1:
                break
            region=region_from_text(parent.get_text(" ",strip=True))
            if region=="Не визначено":
                continue
            seen.add(link)
            for category in sorted(BUD_TOPICS[parts[0]]):
                yield dict(name=name,category=category,region=region,phones=[],website="",source_url=link)
            break

def bud_leads(catalog, categories, regions, region_from_text, cancel):
    response=catalog.get(BUD_CITIES,cancel)
    if not response:
        raise OSError("Будмапа: міста недоступні")
    actual,soup=response
    city_urls=set()
    for a in soup.find_all("a",href=True):
        link=local_link(actual,a["href"],"budmapa.com.ua")
        if re.fullmatch(r"/misto/[^/]+/?",urlsplit(link).path) and region_from_text(a.get_text(" ",strip=True)) in regions:
            city_urls.add(link)
    seen=set()
    for url in sorted(city_urls) or [BUDMAPA]:
        response=catalog.get(url,cancel)
        if not response:
            continue
        for lead in bud_profiles(response[1],response[0],region_from_text):
            key=(lead["source_url"],lead["category"])
            if key in seen or lead["category"] not in categories or lead["region"] not in regions:
                continue
            seen.add(key)
            # These cards often have only the directory support number.
            # Never collect tel links from Budmapa; only official-site references.
            page=catalog.get(lead["source_url"],cancel)
            if page:
                lead["website"]=explicit_site(page[1],{"budmapa.com.ua","facebook.com","instagram.com","t.me"})
            yield lead

def rab_profiles(soup,url,category,region_from_text):
    seen=set()
    for a in soup.find_all("a",href=True):
        profile=local_link(url,a["href"],"www.rabotniki.ua")
        name=a.get_text(" ",strip=True)
        if not re.fullmatch(r"/uk/\d+/?",urlsplit(profile).path) or not re.match(r"^(Компанія|Бригада)\s+",name) or profile in seen:
            continue
        for parent in a.parents:
            if parent.name in {"body","html"}:
                break
            links={local_link(url,x["href"],"www.rabotniki.ua") for x in parent.find_all("a",href=True)
                   if re.match(r"^(Компанія|Бригада|Майстер)\s+",x.get_text(" ",strip=True))}
            if len(links-{""})>1:
                break
            text=parent.get_text(" ",strip=True)
            region=region_from_text(text.split("Зареєстрований",1)[0])
            if region=="Не визначено":
                continue
            phones=set()
            # Only public labelled numbers within the individual card, never masked values.
            for link in parent.select("a[href^='tel:']"):
                if link.get_text(" ",strip=True):
                    phones.update(parse_ua_phones(link.get_text(" ",strip=True)))
            for m in re.finditer(r"(?:телефон|тел\.|тел:)\s*:?\s*([+\d() _\-]{10,35}(?:\s+або\s+[+\d() _\-]{10,35})?)",text,re.I):
                phones.update(parse_ua_phones(m.group(1).replace("_"," ")))
            seen.add(profile)
            yield dict(name=name,region=region,category=category,phones=sorted(phones),
                       website=explicit_site(parent,{"rabotniki.ua","facebook.com","instagram.com","t.me"}),source_url=profile)
            break

def rab_leads(catalog,categories,regions,region_from_text,cancel,con):
    response=catalog.get(RABOTNIKI,cancel)
    if not response:
        raise OSError("Rabotniki.ua: каталог недоступний")
    actual,soup=response
    jobs={}
    for a in soup.find_all("a",href=True):
        label=re.sub(r"\s*\(\s*\d+\s*\)\s*$","",a.get_text(" ",strip=True)).casefold().replace("’","'")
        category=RAB_TOPICS.get(label)
        link=local_link(actual,a["href"],"www.rabotniki.ua")
        if category in categories and link and re.fullmatch(r"/uk/[a-z0-9-]+/?",urlsplit(link).path):
            jobs[link]=category
    for url,category in jobs.items():
        response=catalog.get(url,cancel)
        if not response:
            continue
        actual,soup=response
        urls=set()
        # City links are explicit; never assume the exhibition/city is a firm's address.
        path=urlsplit(actual).path.rstrip("/")
        for a in soup.find_all("a",href=True):
            link=local_link(actual,a["href"],"www.rabotniki.ua")
            if re.fullmatch(re.escape(path)+r"/[a-z0-9-]+/?",urlsplit(link).path) and region_from_text(a.get_text(" ",strip=True)) in regions:
                urls.add(link)
        for start in sorted(urls) or [url]:
            key="rabotniki:"+start
            old=con.execute("SELECT offset FROM source_cursors WHERE source=?",(key,)).fetchone()
            page=int(old["offset"]) if old and old["offset"].isdigit() else 1
            for _ in range(5):
                from urllib.parse import urlencode
                target=start.split("?")[0]+("?"+urlencode({"page":page}) if page>1 else "")
                response=catalog.get(target,cancel)
                if not response:
                    break
                actual,soup=response
                leads=list(rab_profiles(soup,actual,category,region_from_text))
                if not leads:
                    break
                for lead in leads:
                    if lead["region"] in regions:
                        yield lead
                has_next=any(urlsplit(local_link(actual,a["href"],"www.rabotniki.ua")).path==urlsplit(actual).path
                             and parse_qs(urlsplit(local_link(actual,a["href"],"www.rabotniki.ua")).query).get("page")==[str(page+1)]
                             for a in soup.find_all("a",href=True))
                page=page+1 if has_next else 1
                con.execute("""INSERT INTO source_cursors(source,offset,updated_at) VALUES(?,?,CURRENT_TIMESTAMP)
                               ON CONFLICT(source) DO UPDATE SET offset=excluded.offset,updated_at=excluded.updated_at""",(key,str(page)))
                con.commit()
                if not has_next:
                    break

def exhibitor_rows(soup):
    for table in soup.find_all("table"):
        for row in table.find_all("tr"):
            cells=row.find_all("td",recursive=False)
            if len(cells)!=5 or cells[2].get_text(" ",strip=True).casefold()!="україна":
                continue
            name=cells[0].get_text(" ",strip=True)
            link=cells[4].find("a",href=True)
            if not name or not link or not link["href"].startswith(("https://","http://")):
                continue
            website=normalize_url(link["href"])
            host=urlsplit(website).hostname or ""
            if not website or host in {"kyivbuild.com.ua","catalog.pe.com.ua","facebook.com","instagram.com"}:
                continue
            yield name,website

def exhibitor_leads(catalog,reader,categories,regions,region_from_text,known,cancel):
    response=catalog.get(KYIVBUILD,cancel)
    if not response:
        raise OSError("KyivBuild: перелік учасників недоступний")
    for name,website in exhibitor_rows(response[1]):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Пошук зупинено")
        page=reader.get(website)
        if not page:
            continue
        _,soup=page
        desc=soup.select_one('meta[name="description"]')
        description=(soup.title.get_text(" ",strip=True) if soup.title else "")+" "+(desc.get("content","") if desc else "")
        groups=classify(name,{"description":description}) & categories
        if not groups:
            continue
        # Region only from structured address or an existing exact-name/site match.
        evidence=set()
        from .osm_enrich import name_key
        for (key,region),urls in known.items():
            if key==name_key(name) and any(urlsplit(u).hostname==urlsplit(website).hostname for u,_ in urls):
                evidence.add(region)
        for script in soup.select('script[type="application/ld+json"]')[:20]:
            try:
                data=json.loads(script.string or script.get_text())
            except (TypeError,ValueError):
                continue
            items=data if isinstance(data,list) else [data]
            for item in list(items):
                if isinstance(item,dict) and isinstance(item.get("@graph"),list):
                    items.extend(item["@graph"])
            for item in items[:100]:
                if not isinstance(item,dict) or not isinstance(item.get("address"),dict):
                    continue
                addr=item["address"]
                region=region_from_text(str(addr.get("addressRegion",""))+" "+str(addr.get("addressLocality","")))
                if region!="Не визначено":
                    evidence.add(region)
        if len(evidence)!=1:
            continue
        region=next(iter(evidence))
        if region in regions:
            for category in sorted(groups):
                yield dict(name=name,region=region,category=category,phones=[],website=website,source_url=KYIVBUILD)

def park_rows(workbook,region_from_text,source_url):
    """Read only explicitly identified organization/location columns, not arbitrary numbers."""
    for sheet in workbook.worksheets:
        header=None
        for raw in sheet.iter_rows(values_only=True):
            cells=[str(x or "").strip() for x in raw]
            if header is None:
                low=[v.casefold() for v in cells]
                loc=next((i for i,v in enumerate(low) if "місцезнаходження" in v or "область" in v),None)
                mgr=next((i for i,v in enumerate(low) if "керуюч" in v and "компан" in v),None)
                if loc is not None and mgr is not None:
                    header=(loc,mgr)
                continue
            loc,mgr=header
            if max(loc,mgr)>=len(cells):
                continue
            region=region_from_text(cells[loc])
            text=cells[mgr]
            if region=="Не визначено" or not text or "не визначено" in text.casefold():
                continue
            # Require a named legal entity; never use a ministry/municipality contact.
            match=re.search(r"(?im)^\s*((?:ТОВ|ТзОВ|ПП|ПрАТ|АТ|Товариство з обмеженою відповідальністю)\s+[^\n;]+)",text)
            if not match:
                continue
            name=re.split(r"\s+(?:ЄДРПОУ|код|телефон|тел\.|https?://)",match.group(1),maxsplit=1,flags=re.I)[0].strip(" ,")
            if not name:
                continue
            phones=set()
            for m in re.finditer(r"(?:телефон|тел\.)\s*:?\s*([+\d() \-]{10,30})",text,re.I):
                phones.update(parse_ua_phones(m.group(1)))
            for category in sorted(PARK_CATEGORIES):
                yield dict(name=name,region=region,category=category,phones=sorted(phones),website="",source_url=source_url)

def parks_leads(region_from_text,cancel):
    """Public CKAN resource metadata; no credential or undocumented private endpoint."""
    from openpyxl import load_workbook
    from urllib.robotparser import RobotFileParser
    with requests.Session() as session:
        session.headers.update({"User-Agent":USER_AGENT})
        robots=session.get("https://data.gov.ua/robots.txt",timeout=(5,15),allow_redirects=False)
        if robots.status_code not in (200,404):
            raise OSError("Реєстр: robots.txt недоступний")
        policy=RobotFileParser()
        if robots.status_code==200:
            policy.parse(robots.text.splitlines())
            if not policy.can_fetch(USER_AGENT,PARK_API):
                raise OSError("Реєстр: API заборонено robots.txt")
        response=session.get(PARK_API,timeout=(8,30),allow_redirects=False)
        response.raise_for_status()
        payload=response.json()
        if not payload.get("success"):
            raise OSError("Реєстр: API недоступне")
        resources=[r for r in payload["result"].get("resources",[]) if str(r.get("format","")).lower()=="xlsx"
                   and str(r.get("url","")).lower().split("?")[0].endswith(".xlsx")]
        if not resources:
            raise OSError("Реєстр: немає доступного XLSX")
        res=max(resources,key=lambda r:r.get("last_modified") or r.get("created") or "")
        url=res["url"]
        p=urlsplit(url)
        if p.scheme!="https" or p.hostname!="data.gov.ua" or (robots.status_code==200 and not policy.can_fetch(USER_AGENT,url)):
            raise OSError("Реєстр: непідтримувана адреса XLSX")
        data=bytearray()
        with session.get(url,timeout=(8,45),allow_redirects=False,stream=True) as r:
            if r.status_code!=200:
                raise OSError("Реєстр: завантаження недоступне")
            for chunk in r.iter_content(65536):
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Пошук зупинено")
                data.extend(chunk)
                if len(data)>20_000_000:
                    raise OSError("Реєстр: надмірний розмір")
        book=load_workbook(io.BytesIO(data),read_only=True,data_only=True)
        try:
            yield from park_rows(book,region_from_text,PARKS)
        finally:
            book.close()
