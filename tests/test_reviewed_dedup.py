import tempfile
import unittest
from pathlib import Path
from pbradar.core import (connect_db, read_contacts, save_contact, set_phone_status,
                          set_work_selected, set_work_completed, read_work_contacts)

class ReviewedDedupTests(unittest.TestCase):
    def test_filtered_alias_never_appears_new(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"test.sqlite3"
            phone="+380671234567"
            with connect_db(path) as con:
                save_contact(con,"First","Забудовники","Львівська",phone,
                             source_url="https://lun.ua/uk/demo")
                set_phone_status(con,phone,"Не контактувати")
                save_contact(con,"Other","Архітектори","Одеська",phone,
                             source_url="https://www.decor.ua/ua/f/demo/",append_only=True,expand_membership=True)
                # Simulate a legacy conflicting company alias.
                con.execute("UPDATE contacts SET status='Не опрацьований' WHERE company_id=(SELECT id FROM companies WHERE name='Other')")
                self.assertEqual(read_contacts(con,regions={"Одеська"})[0]["status"],"Не контактувати")
                self.assertEqual(read_contacts(con,("Не опрацьований",),regions={"Одеська"}),[])
                self.assertEqual(len(read_contacts(con)),1)
                con.execute("DELETE FROM app_settings WHERE key='reviewed_aliases_v081'")
            with connect_db(path) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM contacts WHERE status='Не опрацьований'").fetchone()[0],0)
                set_phone_status(con,phone,"Не опрацьований")
                self.assertEqual(len(read_contacts(con,("Не опрацьований",),regions={"Одеська"})),1)

    def test_completed_without_explicit_result_stays_reviewed(self):
        with tempfile.TemporaryDirectory() as folder:
            with connect_db(Path(folder)/"test.sqlite3") as con:
                phone="+380501234567"
                save_contact(con,"First","Забудовники","Львівська",phone)
                set_work_selected(con,phone,True)
                set_work_completed(con,phone,True)
                self.assertEqual(read_work_contacts(con,completed=True)[0]["status"],"Опрацьовано")
                save_contact(con,"Other","Архітектори","Київська",phone,append_only=True,expand_membership=True)
                self.assertEqual(read_contacts(con,("Не опрацьований",),regions={"Київська"}),[])
                self.assertEqual(len(read_work_contacts(con,completed=True)),1)
