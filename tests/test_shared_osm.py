import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pbradar.shared_osm import refresh_shared, shared_metadata
from pbradar.osm_enrich import enrich_website, name_key
from pbradar.osm_index import INDEX_VERSION, find_indexed_leads


class Response:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *_):
        pass
    def raise_for_status(self):
        pass
    def json(self):
        return self.payload
    def iter_content(self, _):
        yield self.payload


class SharedTests(unittest.TestCase):
    def test_verified_download_and_corrupt_update_preserve_old(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "fixture.sqlite3"
            target = Path(folder) / "shared.sqlite3"
            asset = "osm-index-1-1.sqlite3"
            with sqlite3.connect(source) as con:
                con.executescript("""CREATE TABLE meta(key TEXT,value TEXT);
                CREATE TABLE leads(id INTEGER,name TEXT,region TEXT,categories TEXT,website TEXT,social TEXT,phones TEXT,source_url TEXT);
                CREATE TABLE lead_categories(lead_id INTEGER,category TEXT);
                INSERT INTO leads VALUES(1,'Бюро','Львівська','Архітектори','','','[]','https://www.openstreetmap.org/node/1');
                INSERT INTO lead_categories VALUES(1,'Архітектори');""")
                con.executemany("INSERT INTO meta VALUES(?,?)", [("version", INDEX_VERSION), ("shared_asset", asset)])
            raw = source.read_bytes()
            manifest = dict(version=INDEX_VERSION,asset=asset,size=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            with patch("pbradar.shared_osm.requests.get", side_effect=[Response(manifest),Response(raw)]):
                self.assertTrue(refresh_shared(target))
            self.assertEqual(shared_metadata(target)["shared_asset"], asset)
            self.assertEqual(len(find_indexed_leads(source, {"Архітектори"}, {"Львівська"}, target,
                                                    shared=True, include_without_contacts=True)), 1)
            with patch("pbradar.shared_osm.requests.get", return_value=Response(manifest)):
                self.assertFalse(refresh_shared(target))
            manifest["asset"] = "osm-index-2-1.sqlite3"
            with patch("pbradar.shared_osm.requests.get", side_effect=[Response(manifest),Response(b"bad")]):
                with self.assertRaises(ValueError):
                    refresh_shared(target)
            self.assertEqual(target.read_bytes(), raw)

    def test_conservative_enrichment(self):
        lead = {"name": "Будівельна фірма", "region": "Львівська", "website": ""}
        key = (name_key(lead["name"]),lead["region"])
        self.assertEqual(enrich_website(lead,{key:{("https://example.org","12345678")}})["website"],"https://example.org")
        self.assertEqual(enrich_website(lead,{key:{("https://a.org","1"),("https://b.org","2")}}),lead)
