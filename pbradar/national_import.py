"""Import the ready national index, without re-reading PBF or visiting websites."""
from contextlib import closing
import hashlib
from .core import CATEGORIES, REGIONS, connect_db, save_contact, parse_ua_phones, region_coverage, read_setting, write_setting
from .osm_index import INDEX_FILE, index_is_current, find_indexed_leads
from .osm_storage import OSM_FILE
from .shared_osm import SHARED_INDEX, refresh_shared, shared_metadata


def import_index_rows(con, leads, cancel, progress=None, refresh=None, on_progress=None):
    new = 0
    phones = 0
    for i, lead in enumerate(leads, 1):
        if cancel.is_set():
            raise InterruptedError()
        for raw in lead["phones"]:
            for phone in parse_ua_phones(raw):
                new += save_contact(con, lead["name"], lead["category"], lead["region"],
                                    phone, lead["website"], lead["source_url"],
                                    social=lead.get("social", ""), append_only=True,
                                    expand_membership=True)
                phones += 1
        if i % 200 == 0 or i == len(leads):
            con.commit()
            if on_progress:
                on_progress(i, len(leads))
            if progress:
                progress(f"OSM · імпорт {i:,}/{len(leads):,} · +{new:,} нових номерів")
    if refresh:
        refresh()
    return new, phones


def import_nationwide_osm(cancel, progress=None, refresh=None, db_path=None, on_progress=None):
    """Use local and shared index snapshots; never force a PBF rebuild."""
    indexes = []
    if index_is_current(OSM_FILE, INDEX_FILE):
        indexes.append((INDEX_FILE, False, "local:" + str(INDEX_FILE.stat().st_mtime_ns)))
    if progress:
        progress("OSM · перевіряю готовий спільний індекс України…")
    try:
        refresh_shared(progress=progress, cancel=cancel)
    except InterruptedError:
        raise
    except Exception:
        if progress:
            progress("OSM · спільний сервер недоступний, використовую наявний індекс")
    meta = shared_metadata()
    if meta:
        indexes.append((SHARED_INDEX, True, "shared:" + meta["shared_asset"]))
    if not indexes:
        raise RuntimeError("Готового індексу немає. PBF не перечитувався; спробуй оновити індекс OSM.")
    total_new, total_phones = 0, 0
    with closing(connect_db(db_path) if db_path is not None else connect_db()) as con, con:
        for path, shared, signature in indexes:
            key = "osm_direct_v078:" + hashlib.sha256(signature.encode()).hexdigest()
            if read_setting(con, key):
                continue
            leads = [r for r in find_indexed_leads(OSM_FILE, set(CATEGORIES), set(), db_path=path, shared=shared)
                     if r["phones"]]
            if on_progress:
                on_progress(0, len(leads))
            new, phones = import_index_rows(con, leads, cancel, progress, refresh, on_progress)
            total_new += new
            total_phones += phones
            write_setting(con, key, "done")
            con.commit()
        counts = region_coverage(con)
    if refresh:
        refresh()
    covered = sum(counts.get(r, 0) > 0 for r in REGIONS)
    return (f"OSM · +{total_new:,} нових номерів · {total_phones:,} перевірених записів · "
            f"покриття бази {covered}/{len(REGIONS)} регіонів. Без повторної індексації.")
