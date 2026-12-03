"""Import existing authorized CRM contacts locally, never upload to a mail provider."""
from __future__ import annotations

import csv
from collections import Counter

from .mailhunt import normalize_email, save_address, record_permission


def import_rows(con, rows):
    counts = Counter(imported=0, existing=0, invalid=0)
    for row in rows:
        try:
            email = normalize_email(str(row.get("email") or ""))
        except ValueError:
            counts["invalid"] += 1
            continue
        existed = con.execute("SELECT 1 FROM mh_addresses WHERE email=?", (email,)).fetchone()
        save_address(con, email, str(row.get("company") or ""), str(row.get("source") or ""))
        counts["existing" if existed else "imported"] += 1
    return dict(counts)


def csv_rows(file):
    sample = file.read(4096)
    file.seek(0)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = "excel"
    reader = csv.DictReader(file, dialect=dialect)
    names = {str(n).strip().casefold(): n for n in (reader.fieldnames or [])}
    email_field = names.get("email") or names.get("e-mail") or names.get("електронна пошта")
    if not email_field:
        raise ValueError("CSV має містити колонку email")
    company_field = names.get("company") or names.get("компанія") or ""
    for row in reader:
        yield {"email": row.get(email_field), "company": row.get(company_field),
               "source": "CSV · локальний імпорт"}


def bitrix_rows(api, manager_id):
    """Only records assigned to the selected authenticated manager. No mutations."""
    if not str(manager_id).isdigit() or int(manager_id) <= 0:
        raise ValueError("Не визначено відповідального менеджера")
    for kind, title_field in (("company", "TITLE"), ("contact", "NAME")):
        fields = ["ID", "ASSIGNED_BY_ID", title_field, "EMAIL"]
        if kind == "contact":
            fields += ["LAST_NAME"]
        for row in api.rows(f"crm.{kind}.list",
                            filter={"ASSIGNED_BY_ID": int(manager_id)},
                            select=fields, order={"ID": "ASC"}):
            if str(row.get("ASSIGNED_BY_ID")) != str(manager_id):
                continue
            name = str(row.get(title_field) or "")
            if kind == "contact":
                name = (name + " " + str(row.get("LAST_NAME") or "")).strip()
            for item in row.get("EMAIL") or []:
                if isinstance(item, dict) and item.get("VALUE"):
                    yield {"email": item["VALUE"], "company": name,
                           "source": f"Bitrix24 {kind} #{row.get('ID', '')}"}


def consent_csv_rows(file):
    """Explicit consent records from an authorized source, never a scraped list."""
    sample = file.read(4096)
    file.seek(0)
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = "excel"
    reader = csv.DictReader(file, dialect=dialect)
    names = {str(n).strip().casefold(): n for n in (reader.fieldnames or [])}
    if not {"email","consent","evidence"}.issubset(names):
        raise ValueError("Потрібні колонки email, consent, evidence")
    for row in reader:
        yield {key:str(row.get(names.get(key,"")) or "").strip()
               for key in ("email","consent","evidence")}


def import_consents(con, rows):
    """Add only explicit opt-in with evidence to existing local addresses.
    Never re-subscribe a blocked contact or create a new address.
    """
    counts = Counter(confirmed=0, blocked=0, missing=0, invalid=0, duplicate=0)
    seen = set()
    for row in rows:
        try:
            address = normalize_email(row["email"])
        except (KeyError,ValueError):
            counts["invalid"] += 1
            continue
        if row.get("consent") != "marketing_opt_in" or not row.get("evidence","").strip():
            counts["invalid"] += 1
            continue
        if address.casefold() in seen:
            counts["duplicate"] += 1
            continue
        seen.add(address.casefold())
        if not con.execute("SELECT 1 FROM mh_addresses WHERE email=?",(address,)).fetchone():
            counts["missing"] += 1
            continue
        if con.execute("SELECT 1 FROM mh_suppression WHERE email=?",(address,)).fetchone():
            counts["blocked"] += 1
            continue
        record_permission(con,address,"marketing_opt_in",row["evidence"])
        counts["confirmed"] += 1
    return dict(counts)
