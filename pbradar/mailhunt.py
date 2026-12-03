"""MailHunt local-first MVP. No provider or live sending is enabled."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone

EMAIL = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")

TEMPLATES = {
    "Перше знайомство — після погодження": ("Матеріали POLSKI BRAMY щодо воріт та огороджень",
        "Добрий день!\n\nДякуємо за згоду отримати інформацію про рішення WIŚNIOWSKI. Ми — POLSKI BRAMY. Допомагаємо з підбором, монтажем та сервісом воріт і огороджень.\n\nЯкщо підкажете тип вашого об’єкта, підберемо відповідні матеріали.\n\nНаш сайт: https://wisniowski.pl.ua/\n\nЯкщо не бажаєте отримувати подальші маркетингові повідомлення, відповідайте «Відписатися».\n\nЗ повагою,\nКоманда POLSKI BRAMY"),
    "Забудовники": ("Рішення WIŚNIOWSKI для вашого проєкту",
        "Добрий день!\n\nЗа вашим запитом надсилаємо інформацію про ворота та огородження WIŚNIOWSKI.\n\nhttps://wisniowski.pl.ua/\n\nЗ повагою,\nКоманда WIŚNIOWSKI"),
    "Промислові підприємства": ("Промислові ворота та огородження WIŚNIOWSKI",
        "Добрий день!\n\nЗа вашим запитом надсилаємо інформацію про промислові рішення WIŚNIOWSKI.\n\nhttps://wisniowski.pl.ua/\n\nЗ повагою,\nКоманда WIŚNIOWSKI"),
    "Архітектори": ("Технічні матеріали WIŚNIOWSKI",
        "Добрий день!\n\nЗа вашим запитом готові надати технічні матеріали щодо воріт та огороджень WIŚNIOWSKI.\n\nhttps://wisniowski.pl.ua/\n\nЗ повагою,\nКоманда WIŚNIOWSKI"),
}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_email(value):
    value = value.strip()
    if len(value) > 254 or not EMAIL.fullmatch(value):
        raise ValueError("Некоректна email-адреса")
    local, domain = value.rsplit("@", 1)
    if len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in local:
        raise ValueError("Некоректна email-адреса")
    if any(len(label) > 63 or label.startswith("-") or label.endswith("-") for label in domain.split(".")):
        raise ValueError("Некоректний домен")
    return local + "@" + domain.lower()


def init_schema(con: sqlite3.Connection):
    con.executescript("""
    CREATE TABLE IF NOT EXISTS mh_addresses (
        email TEXT PRIMARY KEY COLLATE NOCASE,
        company TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT '',
        basis TEXT NOT NULL DEFAULT '',
        evidence TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mh_suppression (
        email TEXT PRIMARY KEY COLLATE NOCASE,
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mh_drafts (
        id INTEGER PRIMARY KEY,
        email TEXT NOT NULL COLLATE NOCASE,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS mh_audit (
        id INTEGER PRIMARY KEY,
        email TEXT NOT NULL,
        action TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)


def save_address(con, email, company="", source=""):
    email = normalize_email(email)
    con.execute("""INSERT INTO mh_addresses(email, company, source, updated_at)
        VALUES(?,?,?,?) ON CONFLICT(email) DO UPDATE SET
        company=CASE WHEN excluded.company<>'' THEN excluded.company ELSE company END,
        source=CASE WHEN excluded.source<>'' THEN excluded.source ELSE source END,
        updated_at=excluded.updated_at""", (email, company.strip(), source.strip(), now()))
    return email


def record_permission(con, email, basis, evidence):
    email = normalize_email(email)
    if basis not in ("requested_reply", "marketing_opt_in") or not evidence.strip():
        raise ValueError("Вкажіть підтверджену підставу та джерело підтвердження")
    if not con.execute("SELECT 1 FROM mh_addresses WHERE email=?", (email,)).fetchone():
        raise ValueError("Спочатку збережіть контакт")
    con.execute("UPDATE mh_addresses SET basis=?, evidence=?, updated_at=? WHERE email=?",
                (basis, evidence.strip(), now(), email))
    con.execute("INSERT INTO mh_audit(email,action,created_at) VALUES(?,?,?)",
                (email, "permission:" + basis, now()))


def suppress(con, email, reason):
    email = normalize_email(email)
    if not reason.strip():
        raise ValueError("Вкажіть причину")
    con.execute("INSERT OR IGNORE INTO mh_suppression VALUES(?,?,?)", (email, reason.strip(), now()))
    con.execute("INSERT INTO mh_audit(email,action,created_at) VALUES(?,?,?)", (email, "suppressed", now()))


def eligible(con, email, marketing=False):
    email = normalize_email(email)
    if con.execute("SELECT 1 FROM mh_suppression WHERE email=?", (email,)).fetchone():
        return False
    row = con.execute("SELECT basis,evidence FROM mh_addresses WHERE email=?", (email,)).fetchone()
    return bool(row and row[1] and (row[0] == "marketing_opt_in" if marketing else
                row[0] in ("marketing_opt_in", "requested_reply")))


def save_draft(con, email, subject, body):
    email = normalize_email(email)
    if not subject.strip() or not body.strip() or "\n" in subject or "\r" in subject:
        raise ValueError("Заповніть тему та текст листа")
    if not eligible(con, email):
        raise ValueError("Немає підтвердженої підстави або адреса у стоп-листі")
    cur = con.execute("INSERT INTO mh_drafts(email,subject,body,created_at) VALUES(?,?,?,?)",
                      (email, subject.strip(), body.strip(), now()))
    con.execute("INSERT INTO mh_audit(email,action,created_at) VALUES(?,?,?)", (email, "draft_saved", now()))
    return cur.lastrowid


def campaign_preview(con, company_contains=""):
    """Read-only eligibility review; never send or enqueue anything."""
    rows = con.execute("""SELECT a.email,a.company,a.basis,a.evidence,s.reason
        FROM mh_addresses a LEFT JOIN mh_suppression s ON a.email=s.email
        ORDER BY a.company COLLATE NOCASE,a.email COLLATE NOCASE""").fetchall()
    result = {"eligible": [], "missing_permission": [], "suppressed": []}
    needle = company_contains.strip().casefold()
    for email, company, basis, evidence, reason in rows:
        if needle and needle not in company.casefold():
            continue
        if reason is not None:
            key = "suppressed"
        elif basis == "marketing_opt_in" and evidence.strip():
            key = "eligible"
        else:
            key = "missing_permission"
        result[key].append((email, company))
    return result
