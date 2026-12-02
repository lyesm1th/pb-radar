"""Conservative local cross-source website matching, never exports manager data."""
import re
from collections import defaultdict

from .core import normalize_url


def name_key(name):
    return re.sub(r"\W+", "", str(name or "").casefold())


def known_websites(con):
    result = defaultdict(set)
    rows = con.execute("""SELECT p.name,p.website,COALESCE(cr.region,p.region),p.edrpou
                          FROM companies p LEFT JOIN company_regions cr ON cr.company_id=p.id
                          WHERE p.website != ''""")
    for name, website, region, edrpou in rows:
        key = name_key(name)
        url = normalize_url(website)
        if len(key) >= 8 and url:
            for r in region.split(", "):
                result[(key, r)].add((url, edrpou or ""))
    return result


def enrich_website(lead, known):
    if lead.get("website") or lead["name"].startswith("Без назви"):
        return lead
    matches = known.get((name_key(lead["name"]), lead["region"]), set())
    # Ambiguous same-name businesses are not joined. Do not copy unverified phones.
    urls = {url for url, _ in matches}
    registry_ids = {edr for _, edr in matches if edr}
    if len(urls) != 1 or len(registry_ids) > 1:
        return lead
    return {**lead, "website": next(iter(urls))}
