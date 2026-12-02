"""Contact extraction, category matching, URL normalization and persistent storage."""

from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlparse

from .sources import source_label

import phonenumbers

BASE_DIR = Path(os.getenv("LOCALAPPDATA") or (Path.home() / ".local" / "share")) / "PB-Radar"
DB_PATH = BASE_DIR / "contacts.sqlite3"

CATEGORIES = (
    "Архітектори", "Архітектурні бюро", "Дизайнери інтер'єру",
    "Дизайнери екстер'єру", "Ландшафтні дизайнери", "Забудовники",
    "Генпідрядні організації", "Будівельні компанії", "Виконроби",
    "Проєктні організації", "Відділи закупівель", "Монтажні організації",
    "Підрядники приватного будівництва", "Промислове будівництво",
    "Будівництво складів", "Металоконструкції", "Протипожежні системи",
)

REGIONS = (
    "Вінницька", "Волинська", "Дніпропетровська", "Донецька", "Житомирська",
    "Закарпатська", "Запорізька", "Івано-Франківська", "Київська", "Кіровоградська",
    "Луганська", "Львівська", "Миколаївська", "Одеська", "Полтавська",
    "Рівненська", "Сумська", "Тернопільська", "Харківська", "Херсонська",
    "Хмельницька", "Черкаська", "Чернівецька", "Чернігівська", "м. Київ",
    "АР Крим", "м. Севастополь",
)

CONTACT_STATUSES = (
    "Не опрацьований", "Опрацьовано", "Зателефонували", "Не відповідає",
    "Номер недійсний", "Не цікавить співпраця", "Потенційний партнер",
    "Співпрацюємо", "Не контактувати", "Зацікавило", "Не актуально", "Не працюють", "Невалідний лід",
)

OWNERSHIP_TYPES = ("Приватна", "Державна / комунальна", "Не визначено")
OWNERSHIP_FILTERS = ("Без державних", "Тільки приватні", "Державні", "Не визначено", "Усі")


def classify_ownership(name: str, *, buyer_kind: str = "") -> str:
    """Conservative classification; an organization's name is not an ownership registry.

    Prozorro's official ``procuringEntity.kind`` distinguishes public buyers.
    ``special`` may include entities with different ownership, so it remains
    unknown without a clear legal-form hint. Managers can override the result.
    """
    kind = buyer_kind.casefold().strip()
    if kind in {"authority", "central", "defense", "general", "other", "social"}:
        return "Державна / комунальна"
    upper = re.sub(r"\s+", " ", name or "").upper().strip(' "«»')
    if re.search(r"\b(КОМУНАЛЬН(?:Е|А|ИЙ|ОГО)|ДЕРЖАВН(?:Е|А|ИЙ|ОГО)|БЮДЖЕТН(?:А|Е)|ВІЙСЬКОВА ЧАСТИНА|"
                 r"МІСЬКА РАДА|СЕЛИЩНА РАДА|СІЛЬСЬКА РАДА|РАЙОННА ДЕРЖАВНА АДМІНІСТРАЦІЯ)\b", upper):
        return "Державна / комунальна"
    if re.match(r"^(ТОВ|ТЗОВ|ФОП|ПП|ПРИВАТНЕ ПІДПРИЄМСТВО)\b", upper):
        return "Приватна"
    return "Не визначено"


def filter_ownership(rows: list[dict], mode: str) -> list[dict]:
    if mode == "Без державних":
        return [row for row in rows if row["ownership"] != "Державна / комунальна"]
    mapping = {"Тільки приватні": "Приватна", "Державні": "Державна / комунальна",
               "Не визначено": "Не визначено"}
    return [row for row in rows if row["ownership"] == mapping[mode]] if mode in mapping else rows


def group_contacts_by_company(rows: list[dict]) -> list[list[dict]]:
    """Group display rows by official company ID or a stable local company key.

    Each number retains its individual status and source in the children. We
    deliberately do not merge similar names unless a shared EDRPOU confirms
    that the records refer to the same registered entity.
    """
    groups: dict[str, list[dict]] = {}
    for row in rows:
        key = ("edr:" + str(row["edrpou"])) if row.get("edrpou") else (
            "company:" + str(row["company_id"]) if row.get("company_id") else
            "row:" + str(row.get("id", "")))
        groups.setdefault(key, []).append(row)
    return list(groups.values())

# Match business categories using public OSM tags and business names. Inference
# does not imply the phone belongs to a named individual or department.
RULES = {
    "Архітектори": ("архітектор", "архитектор", "architect"),
    "Архітектурні бюро": ("архітектурн", "архитектурн", "architectural", "architecture"),
    "Дизайнери інтер'єру": ("інтер'єр", "інтер’єр", "интерьер", "interior design", "interior architect"),
    "Дизайнери екстер'єру": ("екстер'єр", "екстер’єр", "экстерьер", "exterior design"),
    "Ландшафтні дизайнери": ("ландшафтн", "ландшафтний дизайн", "landscape design", "landscape architect"),
    "Забудовники": ("забудовник", "девелопер", "девелопмент", "real estate developer", "property development"),
    "Генпідрядні організації": ("генпідряд", "генподряд", "general contractor", "генеральний підряд"),
    "Будівельні компанії": ("будівельн", "строительн", "construction company", "будівництв", "стройкомпан", "будсервіс"),
    "Виконроби": ("виконроб", "прораб", "site foreman"),
    "Проєктні організації": ("проєктуван", "проектуван", "проєктн", "проектн", "інжиніринг", "инжиниринг", "engineering firm"),
    "Відділи закупівель": ("відділ закупів", "отдел закуп", "procurement department", "тендерний відділ"),
    "Монтажні організації": ("монтажн", "монтажні", "будмонтаж", "installation contractor"),
    "Підрядники приватного будівництва": ("котеджне будівництво", "будівництво котедж", "будівництво будинків", "house builder", "home builder"),
    "Промислове будівництво": ("промислове будівництво", "промышленное строительство", "industrial construction"),
    "Будівництво складів": ("будівництво складів", "складське будівництво", "warehouse construction"),
    "Металоконструкції": ("металоконструк", "металлоконструк", "steel structure", "steel fabrication"),
    "Протипожежні системи": ("протипожеж", "пожежна сигналіз", "пожарная сигнализ", "fire protection", "fire safety system"),
}


def classify(name: str, tags: dict[str, str]) -> set[str]:
    # Tags describing a site/building (e.g. landuse=industrial, building=warehouse)
    # are NOT evidence that the site operator builds such structures for clients.
    blob = " ".join([name, *(tags.get(field, "") for field in (
        "description", "name:en", "name:uk", "name:ru", "brand", "operator",
        "company", "business", "service"))]).lower()
    groups = {cat for cat, words in RULES.items() if any(w in blob for w in words)}
    office = tags.get("office", "").lower()
    craft = tags.get("craft", "").lower()
    company = tags.get("company", "").lower()
    if office in {"architect", "architecture"}:
        groups.update(("Архітектори", "Архітектурні бюро"))
    if office in {"construction", "construction_company", "building_contractor"} or company == "construction":
        groups.add("Будівельні компанії")
    if office in {"engineer", "engineering"} or company in {"civil_engineering", "engineering"}:
        groups.add("Проєктні організації")
    if office in {"property_developer", "developer"} or company in {"property_development", "developer"}:
        groups.add("Забудовники")
    if craft in {"builder", "roofer", "plasterer", "floorer", "carpenter", "stonemason"}:
        groups.add("Підрядники приватного будівництва")
    if craft in {"builder", "roofer"}:
        groups.add("Будівельні компанії")
    if craft in {"interior_designer", "interior_design"}:
        groups.add("Дизайнери інтер'єру")
    if office in {"interior_design", "interior_designer"}:
        groups.add("Дизайнери інтер'єру")
    if office in {"landscape_architect", "landscape_design"}:
        groups.add("Ландшафтні дизайнери")
    if craft in {"landscape_gardener", "landscape_architect", "landscape_designer"}:
        groups.add("Ландшафтні дизайнери")
    if craft in {"window_construction", "door_construction", "floorer", "plasterer", "electrician"}:
        groups.add("Монтажні організації")
    if craft in {"metal_construction", "metalworking", "welder", "steelworker"}:
        groups.add("Металоконструкції")
    if office in {"fire_protection", "fire_safety"}:
        groups.add("Протипожежні системи")
    return groups


def parse_ua_phones(text: str) -> list[str]:
    """Return deduplicated Ukrainian dialable numbers in E.164 format."""
    results: list[str] = []
    for match in phonenumbers.PhoneNumberMatcher(text, "UA", leniency=phonenumbers.Leniency.VALID):
        obj = match.number
        if obj.country_code != 380 or not phonenumbers.is_valid_number(obj):
            continue
        number = phonenumbers.format_number(obj, phonenumbers.PhoneNumberFormat.E164)
        if number not in results:
            results.append(number)
    return results


def normalize_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        return ""
    return value


def company_key(name: str, website: str, region: str) -> str:
    parsed = urlparse(normalize_url(website))
    host = parsed.hostname or ""
    if host:
        host = re.sub(r"^www\.", "", host.lower())
        # A social platform hosts thousands of unrelated companies. Domain alone
        # would collapse them into one record and silently lose their contacts.
        shared_hosts = {"facebook.com", "instagram.com", "linkedin.com", "behance.net",
                        "t.me", "sites.google.com", "linktr.ee", "youtube.com"}
        if host in shared_hosts:
            path = parsed.path.strip("/").lower()
            if path:
                return f"web:{host}/{path}"
            return f"name:{re.sub(r'\W+', '', name.lower())}:{region.lower()}"
        return f"web:{host}"
    normalized = re.sub(r"\W+", "", name.lower(), flags=re.UNICODE)
    return f"name:{normalized}:{region.lower()}"


def connect_db(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript("""
        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY, company_key TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL, category TEXT NOT NULL, region TEXT NOT NULL,
            website TEXT NOT NULL DEFAULT '', social TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '', checked_at TEXT NOT NULL DEFAULT '',
            activity TEXT NOT NULL DEFAULT 'Невідомо',
            ownership TEXT NOT NULL DEFAULT 'Не визначено',
            ownership_locked INTEGER NOT NULL DEFAULT 0,
            edrpou TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY, company_id INTEGER NOT NULL REFERENCES companies(id),
            phone TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'Не визначено',
            status TEXT NOT NULL DEFAULT 'Не опрацьований',
            found_at TEXT NOT NULL, checked_at TEXT NOT NULL,
            source_url TEXT NOT NULL DEFAULT '',
            UNIQUE(company_id, phone)
        );
        CREATE INDEX IF NOT EXISTS idx_contacts_phone ON contacts(phone);
        CREATE TABLE IF NOT EXISTS baseline_phones (phone TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS contact_sources (
            phone TEXT NOT NULL, source_url TEXT NOT NULL, first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL, PRIMARY KEY(phone,source_url)
        );
        CREATE TABLE IF NOT EXISTS company_categories (
            company_id INTEGER NOT NULL REFERENCES companies(id),
            category TEXT NOT NULL,
            PRIMARY KEY(company_id, category)
        );
        CREATE INDEX IF NOT EXISTS idx_company_categories_category ON company_categories(category);
        CREATE TABLE IF NOT EXISTS company_regions (
            company_id INTEGER NOT NULL REFERENCES companies(id),
            region TEXT NOT NULL,
            PRIMARY KEY(company_id, region)
        );
        CREATE INDEX IF NOT EXISTS idx_company_regions_region ON company_regions(region);
        CREATE TABLE IF NOT EXISTS website_checks (
            website TEXT PRIMARY KEY, checked_at TEXT NOT NULL,
            phone_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS source_cursors (
            source TEXT PRIMARY KEY, offset TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS contact_verifications (
            contact_id INTEGER PRIMARY KEY REFERENCES contacts(id),
            verification TEXT NOT NULL DEFAULT 'Не перевірено',
            verified_owner TEXT NOT NULL DEFAULT '',
            company_state TEXT NOT NULL DEFAULT 'ЄДР не перевірено',
            evidence_url TEXT NOT NULL DEFAULT '',
            verified_website TEXT NOT NULL DEFAULT '',
            verified_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS work_items (
            phone TEXT PRIMARY KEY,
            in_work INTEGER NOT NULL DEFAULT 0,
            company_id INTEGER NOT NULL DEFAULT 0,
            selected_at TEXT NOT NULL DEFAULT '',
            result_note TEXT NOT NULL DEFAULT '',
            last_contact_date TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        );
    """)
    # Backfill provenance once, without changing contact status or work history.
    if not con.execute("SELECT 1 FROM app_settings WHERE key='contact_sources_backfilled'").fetchone():
        con.execute("""INSERT OR IGNORE INTO contact_sources(phone,source_url,first_seen,last_seen)
                       SELECT phone,source_url,found_at,checked_at FROM contacts WHERE source_url != ''""")
        con.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('contact_sources_backfilled','1')")
    # Upgrade pre-0.4.1 databases in place, keeping all manager statuses.
    columns = {row["name"] for row in con.execute("PRAGMA table_info(companies)")}
    migrating = "ownership" not in columns
    if "ownership" not in columns:
        con.execute("ALTER TABLE companies ADD COLUMN ownership TEXT NOT NULL DEFAULT 'Не визначено'")
    if "ownership_locked" not in columns:
        con.execute("ALTER TABLE companies ADD COLUMN ownership_locked INTEGER NOT NULL DEFAULT 0")
    if "edrpou" not in columns:
        con.execute("ALTER TABLE companies ADD COLUMN edrpou TEXT NOT NULL DEFAULT ''")
    if migrating:
        for row in con.execute("SELECT id,name FROM companies"):
            ownership = classify_ownership(row["name"])
            if ownership != "Не визначено":
                con.execute("UPDATE companies SET ownership=? WHERE id=?", (ownership, row["id"]))
    # Backfill before any scan; legacy databases only carried one display field.
    # Multi-category membership prevents a later directory from overwriting an
    # earlier category and making its phone disappear under category filters.
    for row in con.execute("""SELECT id,category FROM companies p WHERE NOT EXISTS
                              (SELECT 1 FROM company_categories cc WHERE cc.company_id=p.id)"""):
        for category in (part.strip() for part in row["category"].split(", ")):
            if category:
                con.execute("INSERT OR IGNORE INTO company_categories(company_id,category) VALUES(?,?)",
                            (row["id"], category))
    con.execute("""INSERT OR IGNORE INTO company_regions(company_id,region)
                   SELECT p.id,p.region FROM companies p WHERE NOT EXISTS
                   (SELECT 1 FROM company_regions cr WHERE cr.company_id=p.id)""")
    # Normalize old combined OSM categories without changing contact history.
    if not con.execute("SELECT 1 FROM app_settings WHERE key='category_membership_v076'").fetchone():
        for row in con.execute("SELECT company_id,category FROM company_categories WHERE category LIKE '%, %'").fetchall():
            parts = [part.strip() for part in row["category"].split(", ")]
            if all(part in CATEGORIES for part in parts):
                con.executemany("INSERT OR IGNORE INTO company_categories(company_id,category) VALUES(?,?)",
                                [(row["company_id"], part) for part in parts])
                con.execute("DELETE FROM company_categories WHERE company_id=? AND category=?",
                            (row["company_id"], row["category"]))
        con.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('category_membership_v076','1')")
    # Seamless upgrade for users who installed the earlier work-list build.
    work_columns = {item["name"] for item in con.execute("PRAGMA table_info(work_items)")}
    if "company_id" not in work_columns:
        con.execute("ALTER TABLE work_items ADD COLUMN company_id INTEGER NOT NULL DEFAULT 0")
    for column, ddl in (("next_contact_date", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_invalid", "INTEGER NOT NULL DEFAULT 0"),
                        ("crm_ready", "INTEGER NOT NULL DEFAULT 0"),
                        ("crm_synced", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_lead_id", "INTEGER NOT NULL DEFAULT 0"),
                        ("crm_title", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_company", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_first_name", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_last_name", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_post", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_target_manager", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_target_portal", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_selected_lead", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_selected_portal", "TEXT NOT NULL DEFAULT ''"),
                        ("crm_stage", "TEXT NOT NULL DEFAULT ''"),
                        ("completed_at", "TEXT NOT NULL DEFAULT ''")):
        if column not in work_columns:
            con.execute(f"ALTER TABLE work_items ADD COLUMN {column} {ddl}")
    # One-time upgrade: the legacy checkbox was represented by any reviewed
    # status. Never re-select these contacts on subsequent application opens.
    if not con.execute("SELECT 1 FROM app_settings WHERE key='work_queue_backfilled'").fetchone():
        con.execute("""INSERT OR IGNORE INTO work_items(phone,in_work,company_id,selected_at,updated_at)
                       SELECT phone,1,company_id,MIN(checked_at),MAX(checked_at)
                       FROM contacts WHERE status != 'Не опрацьований'
                       GROUP BY phone""")
        con.execute("""INSERT INTO app_settings(key,value)
                       VALUES('work_queue_backfilled','1')""")
    con.execute("""UPDATE work_items SET company_id=COALESCE(
                       (SELECT c.company_id FROM contacts c
                        WHERE c.phone=work_items.phone ORDER BY c.id LIMIT 1), 0)
                   WHERE company_id=0""")
    # Recover legacy inconsistent aliases once; do not change non-new outcomes.
    if not con.execute("SELECT 1 FROM app_settings WHERE key='reviewed_aliases_v081'").fetchone():
        con.execute("""UPDATE contacts AS c SET status=(
                       SELECT other.status FROM contacts other
                       WHERE other.phone=c.phone AND other.status<>'Не опрацьований'
                       ORDER BY other.id LIMIT 1)
                       WHERE c.status='Не опрацьований' AND EXISTS(
                       SELECT 1 FROM contacts other WHERE other.phone=c.phone
                       AND other.status<>'Не опрацьований')""")
        con.execute("""UPDATE contacts SET status='Опрацьовано'
                       WHERE status='Не опрацьований' AND EXISTS(
                       SELECT 1 FROM work_items w WHERE w.phone=contacts.phone AND w.completed_at<>'')""")
        con.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('reviewed_aliases_v081','1')")
    return con


def prepare_baseline(path: Path = DB_PATH) -> int:
    """SQLite online backup (including WAL), then freeze the pre-upgrade number set once."""
    from contextlib import closing
    backup = path.parent / "backups" / "contacts-before-0.7.6.sqlite3"
    if path.exists():
        with closing(sqlite3.connect(path, timeout=30)) as src:
            settings = src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_settings'").fetchone()
            frozen = settings and src.execute("SELECT 1 FROM app_settings WHERE key='baseline_v076'").fetchone()
            if not frozen and not backup.exists():
                backup.parent.mkdir(parents=True, exist_ok=True)
                stage = backup.with_suffix(".partial")
                try:
                    with closing(sqlite3.connect(stage)) as dst:
                        src.backup(dst)
                        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                            raise RuntimeError("Резервна копія не пройшла перевірку")
                    stage.replace(backup)
                finally:
                    stage.unlink(missing_ok=True)
    with closing(connect_db(path)) as con, con:
        if not con.execute("SELECT 1 FROM app_settings WHERE key='baseline_v076'").fetchone():
            con.execute("INSERT OR IGNORE INTO baseline_phones(phone) SELECT DISTINCT phone FROM contacts")
            con.execute("INSERT OR IGNORE INTO app_settings(key,value) VALUES('baseline_v076',?)",
                        (dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),))
        return con.execute("SELECT COUNT(*) FROM baseline_phones").fetchone()[0]


def region_coverage(con: sqlite3.Connection) -> dict[str, int]:
    """Count distinct phones with evidence for each region, not just visible rows."""
    counts = dict.fromkeys(REGIONS, 0)
    for region, count in con.execute("""
        SELECT cr.region,COUNT(DISTINCT c.phone) FROM company_regions cr
        JOIN contacts c ON c.company_id=cr.company_id
        WHERE LOWER(c.source_url) NOT LIKE '%prozorro.gov.ua%'
        GROUP BY cr.region
    """):
        counts[region] = count
    return counts


def read_setting(con: sqlite3.Connection, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM app_settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def write_setting(con: sqlite3.Connection, key: str, value: str) -> None:
    con.execute("""INSERT INTO app_settings(key,value) VALUES(?,?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (key, value))


def read_column_widths(con: sqlite3.Connection) -> dict[str, int]:
    try:
        widths = json.loads(read_setting(con, "column_widths", "{}"))
        return {str(k): max(55, min(900, int(v))) for k, v in widths.items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def site_needs_check(con: sqlite3.Connection, website: str,
                     now: dt.datetime | None = None) -> bool:
    """Avoid repeated requests: recheck fruitful sites weekly, empty sites daily."""
    item = con.execute("SELECT checked_at,phone_count FROM website_checks WHERE website=?",
                       (website,)).fetchone()
    if item is None:
        return True
    try:
        last = dt.datetime.fromisoformat(item["checked_at"])
        today = now or dt.datetime.now(dt.timezone.utc)
        return today - last >= dt.timedelta(days=7 if item["phone_count"] else 1)
    except (ValueError, TypeError):
        return True


def mark_site_checked(con: sqlite3.Connection, website: str, phone_count: int) -> None:
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    con.execute("""INSERT INTO website_checks(website,checked_at,phone_count) VALUES(?,?,?)
                   ON CONFLICT(website) DO UPDATE SET checked_at=excluded.checked_at,
                   phone_count=excluded.phone_count""", (website, now, phone_count))


def save_contact(con: sqlite3.Connection, name: str, category: str, region: str,
                 phone: str, website: str = "", source_url: str = "",
                 activity: str = "Невідомо", role: str = "Не визначено",
                 social: str = "", ownership: str = "", edrpou: str = "",
                 *, append_only: bool = False, expand_membership: bool = False) -> bool:
    """Upsert phone and preserve its review status across searches and companies.

    Returns True only if this *phone number* has never been seen before, even
    when the same public number appears on another company's website.
    """
    normalized = parse_ua_phones(phone)
    if len(normalized) != 1:
        raise ValueError("Очікується один коректний український телефон")
    phone = normalized[0]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    if append_only and not expand_membership and con.execute("SELECT 1 FROM contacts WHERE phone=? LIMIT 1", (phone,)).fetchone():
        if source_url:
            con.execute("""INSERT INTO contact_sources(phone,source_url,first_seen,last_seen)
                           VALUES(?,?,?,?) ON CONFLICT(phone,source_url)
                           DO UPDATE SET last_seen=excluded.last_seen""", (phone, source_url, now, now))
        return False
    key = company_key(name, website, region)
    if ownership not in OWNERSHIP_TYPES:
        ownership = classify_ownership(name)
    edrpou = edrpou.strip() if re.fullmatch(r"\d{8}|\d{10}", edrpou.strip()) else ""
    inherited_ownership = None
    if edrpou:
        # A shared home page or a repeated name is not enough to identify a
        # legal entity. Keep distinct registry numbers as distinct companies.
        existing = con.execute("SELECT edrpou FROM companies WHERE company_key=?", (key,)).fetchone()
        if existing and existing["edrpou"] and existing["edrpou"] != edrpou:
            key = "edr:" + edrpou
        prior_owner = con.execute("""SELECT ownership FROM companies
                                    WHERE edrpou=? AND ownership_locked=1 LIMIT 1""",
                                  (edrpou,)).fetchone()
        if prior_owner:
            inherited_ownership = prior_owner["ownership"]
            ownership = inherited_ownership
    con.execute("""
        INSERT INTO companies(company_key, name, category, region, website, social,
                              source_url, checked_at, activity, ownership, edrpou)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(company_key) DO UPDATE SET
            name=excluded.name,
            region=CASE WHEN excluded.region != 'Не визначено' THEN excluded.region ELSE companies.region END,
            website=CASE WHEN excluded.website != '' THEN excluded.website ELSE companies.website END,
            social=CASE WHEN excluded.social != '' THEN excluded.social ELSE companies.social END,
            checked_at=excluded.checked_at,
            activity=CASE WHEN excluded.activity != 'Невідомо' THEN excluded.activity ELSE companies.activity END,
            edrpou=CASE WHEN excluded.edrpou != '' THEN excluded.edrpou ELSE companies.edrpou END,
            ownership=CASE WHEN companies.ownership_locked=1 THEN companies.ownership
                           WHEN excluded.ownership != 'Не визначено' THEN excluded.ownership
                           ELSE companies.ownership END
        WHERE ? = 0
    """, (key, name, category, region, website, social, source_url, now, activity, ownership, edrpou, int(append_only)))
    company_id = con.execute("SELECT id FROM companies WHERE company_key=?", (key,)).fetchone()[0]
    parts = [part.strip() for part in category.split(", ") if part.strip()]
    memberships = parts if parts and all(part in CATEGORIES for part in parts) else [category]
    con.executemany("INSERT OR IGNORE INTO company_categories(company_id,category) VALUES(?,?)",
                    [(company_id, part) for part in memberships])
    if region and region != "Не визначено":
        con.execute("DELETE FROM company_regions WHERE company_id=? AND region='Не визначено'",
                    (company_id,))
        con.execute("INSERT OR IGNORE INTO company_regions(company_id,region) VALUES(?,?)",
                    (company_id, region))
    if inherited_ownership and not append_only:
        con.execute("UPDATE companies SET ownership=?, ownership_locked=1 WHERE id=?",
                    (inherited_ownership, company_id))
    prior = con.execute(
        """SELECT status FROM contacts WHERE phone=?
           ORDER BY CASE WHEN status='Не опрацьований' THEN 1 ELSE 0 END, id
           LIMIT 1""", (phone,)
    ).fetchone()
    inherited_status = prior["status"] if prior else "Не опрацьований"
    con.execute("""
        INSERT INTO contacts(company_id, phone, role, status, found_at, checked_at, source_url)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(company_id,phone) DO UPDATE SET
            checked_at=excluded.checked_at,
            source_url=CASE WHEN excluded.source_url != '' THEN excluded.source_url ELSE contacts.source_url END,
            role=CASE WHEN contacts.role='Не визначено' THEN excluded.role ELSE contacts.role END
        WHERE ? = 0
    """, (company_id, phone, role, inherited_status, now, now, source_url, int(append_only)))
    if source_url:
        con.execute("""INSERT INTO contact_sources(phone,source_url,first_seen,last_seen)
                       VALUES(?,?,?,?) ON CONFLICT(phone,source_url)
                       DO UPDATE SET last_seen=excluded.last_seen""", (phone, source_url, now, now))
    return prior is None


def set_company_ownership(con: sqlite3.Connection, company_id: int, ownership: str) -> None:
    """Manager's decision survives repeated scans and later classification."""
    if ownership not in OWNERSHIP_TYPES:
        raise ValueError("Невідомий тип організації")
    entity = con.execute("SELECT edrpou FROM companies WHERE id=?", (company_id,)).fetchone()
    if entity and entity["edrpou"]:
        con.execute("UPDATE companies SET ownership=?, ownership_locked=1 WHERE edrpou=?",
                    (ownership, entity["edrpou"]))
    else:
        con.execute("UPDATE companies SET ownership=?, ownership_locked=1 WHERE id=?",
                    (ownership, company_id))


def set_phone_status(con: sqlite3.Connection, phone: str, status: str) -> int:
    """Mark every record of the same number so it never reappears as new."""
    if status not in CONTACT_STATUSES:
        raise ValueError("Невідомий статус контакту")
    cursor = con.execute("UPDATE contacts SET status=? WHERE phone=?", (status, phone))
    return cursor.rowcount



def set_work_selected(con: sqlite3.Connection, phone: str, selected: bool,
                      company_id: int = 0) -> None:
    """Move an existing phone to/from the work queue without changing its status."""
    exists = con.execute("SELECT 1 FROM contacts WHERE phone=? LIMIT 1", (phone,)).fetchone()
    if not exists:
        raise ValueError("Номер відсутній у базі")
    if company_id and not con.execute(
            "SELECT 1 FROM contacts WHERE phone=? AND company_id=? LIMIT 1",
            (phone, company_id)).fetchone():
        raise ValueError("Номер не належить вибраній картці організації")
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    con.execute("""
        INSERT INTO work_items(phone,in_work,company_id,selected_at,updated_at)
        VALUES (?,?,?,?,?)
        ON CONFLICT(phone) DO UPDATE SET
            in_work=excluded.in_work,
            completed_at='',
            company_id=CASE WHEN excluded.in_work=1 AND excluded.company_id>0
                            THEN excluded.company_id ELSE work_items.company_id END,
            selected_at=CASE WHEN excluded.in_work=1 AND work_items.in_work=0
                             THEN excluded.selected_at ELSE work_items.selected_at END,
            updated_at=excluded.updated_at
    """, (phone, int(selected), company_id, now if selected else "", now))


def save_work_result(con: sqlite3.Connection, phone: str, status: str,
                     result_note: str, last_contact_date: str = "", *,
                     next_contact_date: str | None = None,
                     crm_invalid: bool | None = None, crm_details: dict | None = None) -> None:
    """Save the manager's report; a note never implies a completed phone call."""
    if status not in CONTACT_STATUSES:
        raise ValueError("Невідомий статус контакту")
    if len(result_note) > 12000:
        raise ValueError("Результат контакту занадто довгий")
    if last_contact_date:
        try:
            parsed = dt.date.fromisoformat(last_contact_date)
        except ValueError as exc:
            raise ValueError("Дата має бути у форматі РРРР-ММ-ДД") from exc
        if parsed > dt.datetime.now().astimezone().date():
            raise ValueError("Дата останнього контакту не може бути в майбутньому")
    if next_contact_date:
        try:
            dt.date.fromisoformat(next_contact_date)
        except ValueError as exc:
            raise ValueError("Некоректна дата наступного контакту") from exc
    if crm_details is not None:
        allowed = ("crm_title", "crm_company", "crm_first_name", "crm_last_name",
                   "crm_post", "crm_target_manager", "crm_target_portal",
                   "crm_selected_lead", "crm_selected_portal", "crm_stage")
        if set(crm_details) - set(allowed):
            raise ValueError("Невідоме поле CRM")
        crm_details = {k: str(crm_details.get(k) or "").strip() for k in allowed}
        if any(len(v) > 250 for v in crm_details.values()):
            raise ValueError("Поле CRM занадто довге")
        manager = crm_details["crm_target_manager"]
        if manager and (not manager.isdigit() or int(manager) <= 0 or not crm_details["crm_target_portal"]):
            raise ValueError("Оберіть менеджера CRM")
        selected = crm_details["crm_selected_lead"]
        if selected and (not selected.isdigit() or int(selected) <= 0 or not crm_details["crm_selected_portal"]):
            raise ValueError("Некоректний вибір ліда CRM")
        if crm_details["crm_stage"] and not selected:
            raise ValueError("Спочатку оберіть існуючий лід CRM")
    item = con.execute("SELECT in_work FROM work_items WHERE phone=?", (phone,)).fetchone()
    if not item or not item["in_work"]:
        raise ValueError("Контакт не перебуває в роботі")
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    set_phone_status(con, phone, status)
    con.execute("""UPDATE work_items SET result_note=?,last_contact_date=?,updated_at=?
                   WHERE phone=?""", (result_note.strip(), last_contact_date, now, phone))
    if next_contact_date is not None or crm_invalid is not None:
        con.execute("""UPDATE work_items SET
                       next_contact_date=COALESCE(?,next_contact_date),
                       crm_invalid=COALESCE(?,crm_invalid),crm_ready=1
                       WHERE phone=?""",
                    (next_contact_date, None if crm_invalid is None else int(crm_invalid), phone))
    if crm_details is not None:
        con.execute("""UPDATE work_items SET crm_title=?,crm_company=?,crm_first_name=?,
                    crm_last_name=?,crm_post=?,crm_target_manager=?,crm_target_portal=?,
                    crm_selected_lead=?,crm_selected_portal=?,crm_stage=?,crm_ready=1
                    WHERE phone=?""", (*[crm_details[k] for k in allowed], phone))


WORK_SORT_KEYS = frozenset((
    "name", "phone", "status", "last_contact_date", "next_contact_date", "contact_result", "source_label",
))


def sort_work_contacts(rows: list[dict], field: str = "last_contact_date",
                       descending: bool = True) -> list[dict]:
    """Sort contact cards; blank dates/results always stay last.

    ISO YYYY-MM-DD strings sort chronologically, and text is case-insensitive.
    Stable secondary key keeps rows in a predictable order after refresh.
    """
    if field not in WORK_SORT_KEYS:
        raise ValueError("Невідоме поле сортування")
    populated = [row for row in rows if str(row.get(field) or "").strip()]
    empty = [row for row in rows if not str(row.get(field) or "").strip()]
    return (sorted(populated,
                   key=lambda row: (str(row.get(field) or "").casefold(),
                                    str(row.get("name") or "").casefold(),
                                    str(row.get("phone") or "")),
                   reverse=descending)
            + sorted(empty, key=lambda row: (str(row.get("name") or "").casefold(),
                                             str(row.get("phone") or ""))))


def set_work_completed(con: sqlite3.Connection, phone: str, completed: bool) -> None:
    """Move between work and completed lists; preserve all CRM and contact data."""
    item = con.execute("SELECT in_work FROM work_items WHERE phone=?", (phone,)).fetchone()
    if not item or not item["in_work"]:
        raise ValueError("Контакт не перебуває у робочому списку")
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    con.execute("UPDATE work_items SET completed_at=?,updated_at=? WHERE phone=?",
                (now if completed else "", now, phone))
    if completed:
        # A manager explicitly marked the card done, even without selecting a call outcome.
        prior = con.execute("""SELECT status FROM contacts WHERE phone=? AND status<>'Не опрацьований'
                               ORDER BY id LIMIT 1""", (phone,)).fetchone()
        con.execute("UPDATE contacts SET status=? WHERE phone=? AND status='Не опрацьований'",
                    (prior["status"] if prior else "Опрацьовано", phone))


def read_work_contacts(con: sqlite3.Connection, *, completed: bool | None = False) -> list[dict]:
    """Active or completed workspace; None returns both. Main filters do not apply."""
    rows = [row for row in read_contacts(con) if row.get("in_work") and
            (completed is None or bool(row.get("completed_at")) == completed)]
    return sorted(rows, key=lambda row: (row["work_updated_at"], row["phone"]), reverse=True)


def read_contacts(con: sqlite3.Connection, statuses: tuple[str, ...] = (),
                  *, include_prozorro: bool = True,
                  categories: set[str] | None = None,
                  regions: set[str] | None = None,
                  cohort: str = "all") -> list[dict]:
    # Show one row per number, prioritizing an already-reviewed association.
    # Filter before ranking: if a number belongs to two organizations, an
    # eligible category/region can still show it instead of silently losing it.
    # None = all; empty set = explicitly no categories/regions selected.
    clauses = ["(?=1 OR LOWER(c2.source_url) NOT LIKE '%prozorro.gov.ua%')"]
    args: list[str | int] = [int(include_prozorro)]
    if cohort not in {"all", "old", "new"}:
        raise ValueError("Невідомий набір контактів")
    if cohort != "all":
        exists = "EXISTS (SELECT 1 FROM baseline_phones bp WHERE bp.phone=c2.phone)"
        clauses.append(exists if cohort == "old" else "NOT " + exists)
    for field, selected in (("category", categories), ("region", regions)):
        if selected is not None:
            if not selected:
                clauses.append("1=0")
            else:
                if field == "category":
                    clauses.append("EXISTS (SELECT 1 FROM company_categories cc WHERE "
                                   "cc.company_id=p2.id AND cc.category IN (" +
                                   ",".join("?" for _ in selected) + "))")
                else:
                    clauses.append("EXISTS (SELECT 1 FROM company_regions cr WHERE "
                                   "cr.company_id=p2.id AND cr.region IN (" +
                                   ",".join("?" for _ in selected) + "))")
                args.extend(sorted(selected))
    filter_sql = " AND ".join(clauses)
    sql = """SELECT c.id, p.id AS company_id, p.name,
                    (SELECT GROUP_CONCAT(cc.category, ', ') FROM company_categories cc
                     WHERE cc.company_id=p.id) AS category,
                    COALESCE((SELECT GROUP_CONCAT(cr.region, ', ') FROM company_regions cr
                              WHERE cr.company_id=p.id), p.region) AS region, c.phone,
                    c.role,
                    CASE WHEN c.status<>'Не опрацьований' THEN c.status
                         ELSE COALESCE((SELECT other.status FROM contacts other
                                        WHERE other.phone=c.phone AND other.status<>'Не опрацьований'
                                        ORDER BY other.id LIMIT 1),
                                       CASE WHEN COALESCE(w.completed_at,'')<>'' THEN 'Опрацьовано'
                                            ELSE c.status END) END AS status,
                    p.website, p.social, c.source_url, c.checked_at,
                    p.activity, p.ownership, p.edrpou,
                    COALESCE(v.verification,'Не перевірено') AS verification,
                    COALESCE(v.verified_owner,'') AS verified_owner,
                    COALESCE(v.company_state,'ЄДР не перевірено') AS company_state,
                    COALESCE(v.evidence_url,'') AS evidence_url,
                    COALESCE(v.verified_at,'') AS verified_at,
                    COALESCE(w.in_work,0) AS in_work,
                    COALESCE(w.completed_at,'') AS completed_at,
                    COALESCE(w.result_note,'') AS contact_result,
                    COALESCE(w.last_contact_date,'') AS last_contact_date,
                    COALESCE(w.updated_at,'') AS work_updated_at,
                    COALESCE(w.next_contact_date,'') AS next_contact_date,
                    COALESCE(w.crm_invalid,0) AS crm_invalid,
                    COALESCE(w.crm_ready,0) AS crm_ready,
                    COALESCE(w.crm_synced,'') AS crm_synced,
                    COALESCE(w.crm_lead_id,0) AS crm_lead_id,
                    COALESCE(w.crm_title,'') AS crm_title,
                    COALESCE(w.crm_company,'') AS crm_company,
                    COALESCE(w.crm_first_name,'') AS crm_first_name,
                    COALESCE(w.crm_last_name,'') AS crm_last_name,
                    COALESCE(w.crm_post,'') AS crm_post,
                    COALESCE(w.crm_target_manager,'') AS crm_target_manager,
                    COALESCE(w.crm_target_portal,'') AS crm_target_portal,
                    COALESCE(w.crm_selected_lead,'') AS crm_selected_lead,
                    COALESCE(w.crm_selected_portal,'') AS crm_selected_portal,
                    COALESCE(w.crm_stage,'') AS crm_stage
             FROM contacts c JOIN companies p ON p.id=c.company_id
             LEFT JOIN contact_verifications v ON v.contact_id=c.id
             LEFT JOIN work_items w ON w.phone=c.phone
             WHERE c.id IN (
                 SELECT id FROM (
                     SELECT c2.id, ROW_NUMBER() OVER (
                         PARTITION BY c2.phone ORDER BY
                         CASE WHEN COALESCE(w2.company_id,0)=p2.id THEN 0 ELSE 1 END,
                         CASE WHEN c2.status='Не опрацьований' THEN 1 ELSE 0 END,
                         CASE WHEN p2.ownership='Державна / комунальна' THEN 1 ELSE 0 END,
                         CASE WHEN LOWER(c2.source_url) LIKE '%prozorro.gov.ua%' THEN 1 ELSE 0 END,
                         c2.id
                     ) AS row_rank FROM contacts c2
                     JOIN companies p2 ON p2.id=c2.company_id
                     LEFT JOIN work_items w2 ON w2.phone=c2.phone
                     WHERE """ + filter_sql + """
                 ) WHERE row_rank = 1
             )"""
    if statuses:
        # Filter the resolved phone status, not the selected company's raw alias.
        sql = "SELECT * FROM (" + sql + ") AS resolved WHERE status IN (" + ",".join("?" for _ in statuses) + ")"
        args.extend(statuses)
        sql += " ORDER BY checked_at DESC, name"
    else:
        sql += " ORDER BY c.checked_at DESC, p.name"
    records = [dict(row) for row in con.execute(sql, args)]
    for record in records:
        record["source_label"] = source_label(record.get("source_url", ""))
        from .verification import call_result
        record["line_state"] = call_result(record.get("status") or "")
    return records


SEARCH_FIELDS = (
    "name", "category", "region", "phone", "role", "status", "website",
    "social", "source_url", "source_label", "checked_at", "activity", "ownership", "edrpou",
    "verification", "verified_owner", "company_state", "line_state", "verified_at",
    "contact_result", "last_contact_date",
)


def filter_contacts(rows: list[dict], query: str) -> list[dict]:
    """Search every displayed/stored contact field; terms can match separately.

    Recognize both +380... and the 0XX... Ukrainian local form so managers
    can paste either number format. Search is offline and read-only.
    """
    terms = query.casefold().replace("’", "'").split()
    if not terms:
        return rows
    result = []
    for row in rows:
        haystack = " ".join(str(row.get(field) or "") for field in SEARCH_FIELDS).casefold().replace("’", "'")
        phone = str(row.get("phone") or "")
        digits = re.sub(r"\D", "", phone)
        local_digits = "0" + digits[3:] if digits.startswith("380") else digits
        if all(term in haystack or (
            (needle := re.sub(r"\D", "", term)) and len(needle) >= 2 and
            (needle in digits or needle in local_digits)
        ) for term in terms):
            result.append(row)
    return result


def visible_link(row: dict) -> str:
    """The actual website/social/source URL shown in the last table column."""
    return str(row.get("website") or row.get("social") or row.get("source_url") or "")


def copyable_contact_value(row: dict, column: str) -> str:
    """Return a real cell value, never a grouped row's phone-count label."""
    if column == "phone" and row.get("is_group"):
        return ""
    if column == "website":
        return visible_link(row)
    return str(row.get(column) or "")


def export_csv(path: Path, rows: list[dict]) -> None:
    headings = ("name", "category", "region", "phone", "role", "status", "ownership", "edrpou",
                "website", "social", "source_url", "source_label", "checked_at", "activity",
                "verification", "verified_owner", "company_state", "line_state", "evidence_url",
                "verified_at", "in_work", "contact_result", "last_contact_date")
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headings, extrasaction="ignore", delimiter=";")
        writer.writeheader()
        # Untrusted business names can begin with spreadsheet formula markers.
        # Prefix such values as text to avoid formula execution on opening CSV.
        for row in rows:
            writer.writerow({key: "'" + str(row.get(key, "")) if str(row.get(key, "")).startswith(("=", "+", "-", "@", "\t", "\r", "\n"))
                             else row.get(key, "") for key in headings})
