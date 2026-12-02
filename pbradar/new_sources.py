"""Conservative B2B directory adapters. Never reveal masked phones or guess domains."""
from __future__ import annotations
import re
from collections import Counter
from urllib.parse import urljoin, urlsplit
from .core import normalize_url, CATEGORIES, REGIONS, connect_db, parse_ua_phones, save_contact, site_needs_check, mark_site_checked
from .catalogs import PoliteCatalogReader, CITIES
from .discovery import CAPITAL_CITIES, name_region, WebsiteReader, read_site_numbers
from .osm_enrich import known_websites, enrich_website
from .extra_sources import (BUD_TOPICS, RAB_TOPICS, PARK_CATEGORIES, bud_leads,
                            rab_leads, exhibitor_leads, parks_leads)

DECOR = "https://www.decor.ua/catalog-services/l-ua-c-ukraine-t-int_design"
KBU = "https://kbu.org.ua/chleny-konfederatsii"
RIA = "https://dom.ria.com/uk/zastroishchiki/"
HOSTS = {"www.decor.ua", "kbu.org.ua", "dom.ria.com"}
CITY_REGION = {v.casefold(): k for k,v in CITIES.items()}
CITY_REGION.update(CAPITAL_CITIES)
CITY_REGION.update({"бровари":"Київська","буча":"Київська","ірпінь":"Київська",
                    "кривий ріг":"Дніпропетровська","маріуполь":"Донецька"})


def region_from_text(text):
    lower = text.casefold()
    for region in REGIONS:
        stem = region.casefold().removesuffix("а")
        if len(stem) > 4 and stem in lower:
            return region
    for city, region in sorted(CITY_REGION.items(), key=lambda x:-len(x[0])):
        if re.search(r"(?<!\w)" + re.escape(city) + r"(?!\w)", lower):
            return region
    return "Не визначено"


def valid_link(base, href, host, pattern):
    url = urljoin(base, href or "")
    p = urlsplit(url)
    if p.scheme == "https" and p.hostname == host and not p.query and re.fullmatch(pattern, p.path):
        return url.rstrip("/") + "/" if p.path.endswith("/") else url
    return ""


def decor_profiles(soup, url):
    """Only direct public phone text from an isolated company listing card."""
    result = []
    seen = set()
    for a in soup.find_all("a", href=True):
        profile = valid_link(url, a["href"], "www.decor.ua", r"/ua/f/[^/]+/?")
        name = a.get_text(" ", strip=True)
        if not profile or not name or name.casefold() == "читати докладніше" or profile in seen:
            continue
        for parent in a.parents:
            if parent.name in {"body","html"}:
                break
            links = {valid_link(url,x["href"],"www.decor.ua",r"/ua/f/[^/]+/?")
                     for x in parent.find_all("a",href=True)} - {""}
            if len(links) > 1:
                break
            text = parent.get_text(" ",strip=True)
            match = re.search(r"Тел\.?\s*:?\s*(.*?)(?:Підрозділи|Читати докладніше|$)",text,re.I)
            if not match:
                continue
            region = region_from_text(text.split(name,1)[0])
            if region == "Не визначено":
                continue
            phones = parse_ua_phones(match.group(1))
            if phones:
                result.append(dict(name=name, region=region, category="Дизайнери інтер'єру",
                                   phones=phones, website="", source_url=profile))
                seen.add(profile)
            break
    return result


KBU_TOPICS = {
    "девелопмент": {"Забудовники"},
    "генпідрядники": {"Генпідрядні організації"},
    "будівельно-монтажні роботи": {"Будівельні компанії","Монтажні організації"},
    "архітектурні та проєктні роботи": {"Архітектурні бюро","Проєктні організації"},
    "промислове будівництво": {"Промислове будівництво"},
    "металопрокат та металоконструкції": {"Металоконструкції"},
    "пожежна система": {"Протипожежні системи"},
    "дизайн інтер'єру": {"Дизайнери інтер'єру"},
    "інженерно-монтажні роботи": {"Монтажні організації"},
}


def kbu_profiles(soup):
    for row in soup.select("tr"):
        cells = row.find_all("td",recursive=False)
        if len(cells) != 3:
            continue
        name, activities, address = [c.get_text(" ",strip=True) for c in cells]
        groups = set()
        for term,categories in KBU_TOPICS.items():
            if term in activities.casefold().replace("’","'"):
                groups.update(categories)
        region = region_from_text(address)
        if not name or not groups or region == "Не визначено":
            continue
        phones = set()
        for a in cells[2].select("a[href^='tel:']"):
            phones.update(parse_ua_phones(a["href"][4:]))
        # Only labelled phones, not postal codes or street numbers.
        for m in re.finditer(r"(?:тел(?:ефон)?\.?)\s*:\s*([+\d() \-]{10,30})",address,re.I):
            phones.update(parse_ua_phones(m.group(1)))
        for category in sorted(groups):
            yield dict(name=name,region=region,category=category,phones=sorted(phones),
                       website="",source_url=KBU)


def ria_profiles(soup, url, region):
    seen=set()
    for a in soup.find_all("a",href=True):
        profile=valid_link(url,a["href"],"dom.ria.com",r"/uk/zastroishchik-[^/]+-\d+/?")
        name=a.get_text(" ",strip=True)
        if not profile or not name or profile in seen or len(name)>150:
            continue
        if any(term in name.casefold() for term in ("рейтинг","перейти","забудовник")):
            continue
        seen.add(profile)
        yield dict(name=name,region=region,category="Забудовники",phones=[],
                   website="",source_url=profile)


def ria_official_site(soup):
    urls=set()
    for link in soup.find_all("a",href=True):
        if link.get_text(" ",strip=True).casefold() not in {"сайт забудовника","офіційний сайт забудовника"}:
            continue
        target=urlsplit(link["href"])
        if target.scheme in {"http","https"} and target.hostname and not target.hostname.endswith(("ria.com","riastatic.com")):
            urls.add(normalize_url(link["href"]))
    return next(iter(urls)) if len(urls)==1 else ""


def scan_new_sources(categories, regions, *, cancel=None, progress=None, refresh=None,
                     db_path=None, reader=None, source_only=None, append_only=False):
    catalog = reader or PoliteCatalogReader()
    result=Counter(new=0, duplicates=0, candidates=0, no_phone=0, unavailable=0)
    with connect_db(db_path) if db_path is not None else connect_db() as con:
        known = known_websites(con)
        sites = {}
        site_reader=WebsiteReader()
        if cancel is not None:
            original_get = site_reader.get
            def checked_get(url):
                if cancel.is_set():
                    raise InterruptedError("Пошук зупинено")
                return original_get(url)
            site_reader.get = checked_get
        def consume(leads):
            for lead in leads:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Пошук зупинено")
                if lead["category"] not in categories or lead["region"] not in regions:
                    continue
                result["candidates"]+=1
                if not lead["phones"]:
                    lead=enrich_website(lead,known)
                    if not lead["website"] and lead["source_url"].startswith("https://dom.ria.com/"):
                        profile=catalog.get(lead["source_url"],cancel)
                        if profile:
                            website=ria_official_site(profile[1])
                            if website:
                                lead={**lead,"website":website}
                numbers={n:lead["source_url"] for n in lead["phones"]}
                website=lead["website"]
                if website and not numbers:
                    if website not in sites and site_needs_check(con,website):
                        sites[website]=read_site_numbers(website,site_reader)[0]
                        mark_site_checked(con,website,len(sites[website]))
                    numbers.update(sites.get(website,{}))
                if not numbers:
                    result["no_phone"]+=1
                for phone, source in numbers.items():
                    added=save_contact(con,lead["name"],lead["category"],lead["region"],phone,
                                       website,source,role="Публічний номер компанії",
                                       activity="Каталог · чинність номера не перевірено", append_only=append_only,
                                       expand_membership=append_only)
                    result["new" if added else "duplicates"]+=1
                    if source != lead["source_url"]:
                        # Preserve the directory association as additional evidence.
                        con.execute("""INSERT OR IGNORE INTO contact_sources(phone,source_url,first_seen,last_seen)
                                       VALUES(?,?,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)""",(phone,lead["source_url"]))
                con.commit()
                if progress and result["candidates"]%25==0:
                    progress(f"Нові джерела: {result['candidates']} кандидатів · нових {result['new']} · повторів {result['duplicates']}")
                if refresh and result["candidates"]%25==0:
                    refresh()
        if source_only in (None, "DECOR.ua") and "Дизайнери інтер'єру" in categories:
            for page in range(1,31):
                url=DECOR if page==1 else DECOR+f"-s-{page}"
                response=catalog.get(url,cancel)
                if not response:
                    result["unavailable"]+=1
                    break
                actual,soup=response
                leads=decor_profiles(soup,actual)
                if not leads:
                    break
                consume(leads)
                if not any(valid_link(actual,a["href"],"www.decor.ua",r"/catalog-services/l-ua-c-ukraine-t-int_design-s-"+str(page+1))
                           for a in soup.find_all("a",href=True)):
                    break
        if source_only in (None, "КБУ") and categories & set().union(*KBU_TOPICS.values()):
            response=catalog.get(KBU,cancel)
            if response:
                consume(kbu_profiles(response[1]))
            else:
                result["unavailable"]+=1
        if source_only in (None, "DIM.RIA") and "Забудовники" in categories:
            response=catalog.get(RIA,cancel)
            if not response:
                result["unavailable"]+=1
            else:
                actual,soup=response
                regional={}
                for a in soup.find_all("a",href=True):
                    label=a.get_text(" ",strip=True)
                    if "будівельні компанії в місті" not in label.casefold():
                        continue
                    region=region_from_text(label)
                    link=valid_link(actual,a["href"],"dom.ria.com",r"/uk/zastroishchiki-[a-z0-9-]+/?")
                    if link and region in regions:
                        regional[region]=link
                for region,url in regional.items():
                    response=catalog.get(url,cancel)
                    if not response:
                        result["unavailable"]+=1
                        continue
                    consume(ria_profiles(response[1],response[0],region))
        jobs = []
        if categories & set().union(*BUD_TOPICS.values()):
            jobs.append(("Будмапа", lambda: bud_leads(catalog,categories,regions,region_from_text,cancel)))
        if categories & set(RAB_TOPICS.values()):
            jobs.append(("Rabotniki.ua", lambda: rab_leads(catalog,categories,regions,region_from_text,cancel,con)))
        if categories:
            jobs.append(("KyivBuild", lambda: exhibitor_leads(catalog,site_reader,categories,regions,region_from_text,known,cancel)))
        if categories & PARK_CATEGORIES:
            jobs.append(("Індустріальні парки", lambda: parks_leads(region_from_text,cancel)))
        for label, run in jobs:
            if source_only is not None and label != source_only:
                continue
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Пошук зупинено")
            if progress:
                progress(f"{label}: перевіряю публічні компанії та робочі телефони…")
            before=result["new"]
            try:
                consume(run())
            except InterruptedError:
                raise
            except (OSError, ValueError, KeyError, TypeError) as exc:
                result["unavailable"]+=1
                if progress:
                    progress(f"{label}: недоступно або змінився формат ({str(exc)[:100]})")
            if progress:
                progress(f"{label}: нових номерів {result['new']-before}")
    if refresh:
        refresh()
    return dict(result)
