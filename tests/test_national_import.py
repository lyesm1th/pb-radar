import tempfile
import threading
import unittest
from pathlib import Path
from pbradar.core import connect_db, save_contact, set_phone_status, set_work_selected, read_contacts, region_coverage
from pbradar.national_import import import_index_rows

class NationalImportTests(unittest.TestCase):
    def test_import_expands_regions_without_overwriting_review(self):
        with tempfile.TemporaryDirectory() as folder:
            with connect_db(Path(folder)/"test.sqlite3") as con:
                phone="+380671234567"
                save_contact(con,"Demo","Забудовники","Львівська",phone,website="https://example.org",
                             source_url="https://lun.ua/uk/demo")
                set_phone_status(con,phone,"Зацікавило")
                set_work_selected(con,phone,True)
                leads=[dict(name="Demo",category="Забудовники",region="Одеська",phones=[phone],
                            website="https://example.org",source_url="https://www.openstreetmap.org/node/1"),
                       dict(name="Other",category="Архітектори",region="Харківська",phones=["+380501234567"],
                            website="",source_url="https://www.openstreetmap.org/node/2")]
                self.assertEqual(import_index_rows(con,leads,threading.Event()),(1,2))
                row=read_contacts(con,regions={"Одеська"})[0]
                self.assertEqual(row["status"],"Зацікавило")
                self.assertTrue(row["in_work"])
                self.assertEqual(row["source_url"],"https://lun.ua/uk/demo")
                self.assertEqual(len(read_contacts(con)),2)
                self.assertEqual(region_coverage(con)["Харківська"],1)
                self.assertEqual(region_coverage(con)["Львівська"],1)
                self.assertEqual(region_coverage(con)["Одеська"],1)
                self.assertEqual(import_index_rows(con,leads,threading.Event()),(0,2))
