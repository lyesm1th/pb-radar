"""LUN developer profiles: publicly rendered business telephones only.

LUN's robots.txt disallows /phone/, /api/ and generic query pagination.
We use its published company sitemap and ordinary public developer pages;
we never call those disallowed phone or tracking endpoints.
"""

from __future__ import annotations

import re
import threading
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import unquote, urlparse, urljoin, quote
from collections import deque
import datetime as dt
import json

from bs4 import BeautifulSoup

from .catalogs import PoliteCatalogReader
from .core import REGIONS, connect_db, normalize_url, parse_ua_phones, save_contact, region_coverage, read_setting, write_setting
from .discovery import CAPITAL_CITIES

LUN_COMPANIES = "https://lun.ua/sitemaps/company_uk.xml"
LUN_LVIV_DEVELOPERS = "https://lun.ua/uk/забудовники-львова"
# Public regional directory routes. Unavailable routes are reported, not fabricated as leads.
REGIONAL_SLUGS = {
    "м. Київ": "києва", "Одеська": "одеси", "Дніпропетровська": "дніпра",
    "Харківська": "харкова", "Тернопільська": "тернополя", "Полтавська": "полтави",
    "Рівненська": "рівного", "Львівська": "львова", "Вінницька": "вінниці",
    "Івано-Франківська": "івано-франківська", "Волинська": "луцька",
    "Житомирська": "житомира", "Закарпатська": "ужгорода", "Запорізька": "запоріжжя",
    "Кіровоградська": "кропивницького", "Миколаївська": "миколаєва",
    "Сумська": "сум", "Херсонська": "херсона", "Хмельницька": "хмельницького",
    "Черкаська": "черкас", "Чернівецька": "чернівців", "Чернігівська": "чернігова",
}


def canonical_profile(url):
    p = urlparse(urljoin("https://lun.ua/", url))
    if p.scheme != "https" or p.hostname != "lun.ua" or p.query or p.fragment:
        return ""
    path = unquote(p.path).rstrip("/")
    if not re.fullmatch(r"/uk/[^/]+", path):
        return ""
    return "https://lun.ua" + quote(path, safe="/-")


def interleave_profiles(groups):
    queues = [deque(group) for group in groups if group]
    seen = set()
    while queues:
        next_round = []
        for q in queues:
            while q:
                url = q.popleft()
                if url not in seen:
                    seen.add(url)
                    yield url
                    break
            if q:
                next_round.append(q)
        queues = next_round

PROJECT_REGIONS = {
    "lviv": "Львівська", "kyiv": "м. Київ", "odesa": "Одеська",
    "dnipro": "Дніпропетровська", "kharkiv": "Харківська",
    "vinnytsia": "Вінницька", "vinnitsa": "Вінницька",
    "lutsk": "Волинська", "zhytomyr": "Житомирська",
    "uzhhorod": "Закарпатська", "uzhgorod": "Закарпатська",
    "zaporizhzhia": "Запорізька", "ivano-frankivsk": "Івано-Франківська",
    "kropyvnytskyi": "Кіровоградська", "mykolaiv": "Миколаївська",
    "poltava": "Полтавська", "rivne": "Рівненська", "sumy": "Сумська",
    "ternopil": "Тернопільська", "kherson": "Херсонська",
    "khmelnytskyi": "Хмельницька", "cherkasy": "Черкаська",
    "chernivtsi": "Чернівецька", "chernihiv": "Чернігівська",
    "donetsk": "Донецька", "luhansk": "Луганська",
}

# New-building pages around Kyiv may use /new/kyiv even when the actual
# location is a suburb in Kyiv oblast, not the city municipality.
KYIV_OBLAST_TOWNS = (
    "бровар", "ірпен", "буч", "вишнев", "борисп", "гостомел", "петропавлівськ",
    "софіївськ", "білогород", "біла церкв", "обухів", "brovary", "irpin",
)


@dataclass(frozen=True)
class LunDeveloper:
    name: str
    phones: tuple[str, ...]
    regions: frozenset[str]
    website: str
    social: str
    source_url: str


def parse_lun_sitemap(xml: str) -> list[str]:
    """Read the official company sitemap; discard all off-domain or query URLs."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ValueError("Некоректна карта профілів ЛУН") from exc
    urls = []
    seen = set()
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1] != "loc" or not item.text:
            continue
        url = item.text.strip()
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.hostname != "lun.ua" or not parsed.path.startswith("/uk/"):
            continue
        if parsed.query or parsed.fragment or url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return urls


def lun_lviv_profiles(html: str) -> list[str]:
    """The first visible Lviv catalog page is public; query pagination is not."""
    soup = BeautifulSoup(html, "html.parser")
    urls = []
    for anchor in soup.select("a.PremiumDevelopersCard[href]"):
        url = anchor.get("href", "")
        parsed = urlparse(url)
        if parsed.scheme == "https" and parsed.hostname == "lun.ua" and parsed.path.startswith("/uk/"):
            if url not in urls:
                urls.append(url)
    return urls


def _developer_regions(soup: BeautifulSoup, url: str) -> frozenset[str]:
    regions = set()
    for anchor in soup.select("a[href]"):
        link = anchor.get("href", "")
        match = re.search(r"(?:https://lun\.ua)?/(?:uk/)?new/([a-z-]+)/", link)
        if match and (region := PROJECT_REGIONS.get(match.group(1))):
            regions.add(region)
    # Some region-specific company pages have no active project cards.
    suffix = unquote(urlparse(url).path).rstrip("/").split("/")[-1].casefold()
    if suffix in CAPITAL_CITIES:
        regions.add(CAPITAL_CITIES[suffix])
    # A city in the title is more precise than the map's /new/kyiv grouping.
    title = soup.title.get_text(" ", strip=True).casefold() if soup.title else ""
    if "м. " in title and any(term in title for term in KYIV_OBLAST_TOWNS):
        regions.discard("м. Київ")
        regions.add("Київська")
    return frozenset(regions or {"Не визначено"})


def parse_lun_developer(html: str, url: str) -> LunDeveloper | None:
    """Read the developer's own tel: and visible official-domain field.

    A project sales number is not treated as the developer's central number;
    only the developer profile's `contacts-phone` is used here.
    """
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.select_one("h1.DeveloperPremium-name") or soup.select_one("h1")
    if not heading:
        return None
    name = " ".join(heading.get_text(" ", strip=True).split())
    if not name:
        return None
    phones = []
    for anchor in soup.select("a[data-testid='contacts-phone'][href^='tel:']"):
        for phone in parse_ua_phones(anchor.get("href", "")[4:]):
            if phone not in phones:
                phones.append(phone)
    website = ""
    redirect_link = soup.select_one("a[data-testid='contacts-redirect'] .UITwoLinerButton-content")
    if redirect_link:
        visible = redirect_link.get_text(" ", strip=True)
        if re.fullmatch(r"[\w.-]+\.[a-zA-Z]{2,}(?:/[^\s]*)?", visible, re.UNICODE):
            candidate = normalize_url(visible)
            if urlparse(candidate).hostname not in {"lun.ua", "www.lun.ua"}:
                website = candidate
    social = ""
    for anchor in soup.select("#developer-external a[href]"):
        link = anchor.get("href", "")
        if urlparse(link).hostname in {"www.facebook.com", "facebook.com", "www.instagram.com", "instagram.com"}:
            social = link
            break
    return LunDeveloper(name, tuple(phones), _developer_regions(soup, url), website, social, url)


def scan_lun(regions: set[str], *, cancel: threading.Event | None = None,
             progress=None, refresh=None, reader: PoliteCatalogReader | None = None,
             db_path=None, max_profiles: int | None = None) -> dict[str, int]:
    """Nationwide, region-fair profile queue with durable per-URL completion."""
    regions = set(REGIONS)
    catalog = reader or PoliteCatalogReader()
    result = dict(profiles=0, with_phone=0, listed=0, new=0, off_region=0,
                  failed=0, total=0, remaining=0, cached=0, regional_failed=0)
    if cancel and cancel.is_set():
        raise InterruptedError()
    sitemap = catalog.get(LUN_COMPANIES, cancel, xml=True)
    sitemap_urls = parse_lun_sitemap(sitemap[1]) if sitemap else []
    sitemap_set = {canonical_profile(u) for u in sitemap_urls} - {""}
    now = dt.datetime.now(dt.timezone.utc)
    def recent(value, days=7):
        try:
            return now-dt.datetime.fromisoformat(value)<dt.timedelta(days=days)
        except (ValueError,TypeError):
            return False
    with connect_db(db_path) if db_path is not None else connect_db() as con:
        counts = region_coverage(con)
        regional_order = sorted(REGIONAL_SLUGS, key=lambda r: (counts.get(r,0), r))
        groups = []
        # Fetch each public first page at most once a week. No query pagination.
        for region in regional_order:
            if cancel and cancel.is_set():
                raise InterruptedError()
            key = "lun:regional:v3:"+region
            try:
                cache=json.loads(read_setting(con,key,"{}"))
            except ValueError:
                cache={}
            if recent(cache.get("at","")) and isinstance(cache.get("urls"),list):
                urls = [canonical_profile(u) for u in cache["urls"] if isinstance(u,str)]
            else:
                if progress:
                    progress(f"ЛУН · регіональний каталог: {region}")
                url="https://lun.ua/uk/забудовники-"+REGIONAL_SLUGS[region]
                response=catalog.get(url,cancel)
                urls=[]
                if response:
                    soup=response[1]
                    # Explicit developer-card links plus sitemap-backed ordinary links.
                    for anchor in soup.select("a[href]"):
                        candidate=canonical_profile(anchor.get("href",""))
                        if candidate and ("PremiumDevelopersCard" in anchor.get("class",[]) or candidate in sitemap_set):
                            urls.append(candidate)
                urls=list(dict.fromkeys(urls))
                if urls:
                    write_setting(con,key,json.dumps({"at":now.isoformat(),"urls":urls},ensure_ascii=False))
                    con.commit()
                else:
                    result["regional_failed"]+=1
            groups.append([u for u in urls if u])
        ordered=list(interleave_profiles(groups))
        regional_urls=set(ordered)
        ordered.extend(u for u in dict.fromkeys(canonical_profile(x) for x in sitemap_urls) if u and u not in regional_urls)
        if not ordered:
            raise RuntimeError("ЛУН: не отримано жодного доступного профілю")
        pending=[]
        for url in ordered:
            key="lun:profile:v3:"+url
            if recent(read_setting(con,key)):
                result["cached"]+=1
            else:
                pending.append(url)
        result["total"]=len(ordered)
        result["remaining"]=len(pending)
        for url in pending[:max_profiles]:
            if cancel and cancel.is_set():
                raise InterruptedError()
            response=catalog.get(url,cancel)
            result["profiles"]+=1
            lead=parse_lun_developer(str(response[1]),url) if response else None
            if lead:
                _store_developer(con,lead,regions,result)
                write_setting(con,"lun:profile:v3:"+url,now.isoformat())
                result["remaining"]-=1
            else:
                result["failed"]+=1
            con.commit()
            if refresh and result["profiles"]%10==0:
                refresh()
            if progress:
                progress(f"ЛУН · профілі {result['profiles']} · нових {result['new']} · "
                         f"залишилось {result['remaining']} · помилок {result['failed']}")
    if refresh:
        refresh()
    return result


def _store_developer(con, lead: LunDeveloper, selected: set[str], result: dict[str, int]) -> None:
    if not lead.phones:
        return
    selected_regions = lead.regions & selected
    if not selected_regions:
        if lead.regions == frozenset({"Не визначено"}) and len(selected) == len(REGIONS):
            selected_regions = {"Не визначено"}
        else:
            result["off_region"] += 1
            return
    result["with_phone"] += 1
    for region in sorted(selected_regions):
        for phone in lead.phones:
            result["new"] += save_contact(
                con, lead.name, "Забудовники", region, phone,
                website=lead.website, social=lead.social, source_url=lead.source_url,
                role="Телефон девелопера · ЛУН", activity="ЛУН · чинність номера не перевірено",
                append_only=True, expand_membership=True)
            result["listed"] += 1
