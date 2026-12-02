import sqlite3
import tempfile
import unittest
from pathlib import Path
from pbradar.core import (connect_db, prepare_baseline, read_contacts, save_contact,
                          set_phone_status, set_work_selected, save_work_result, write_setting)

class BaselineTests(unittest.TestCase):
    def test_backup_old_new_and_preserve_work(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"contacts.sqlite3"
            phone="+380671234567"
            with connect_db(path) as con:
                save_contact(con,"Бюро","Архітектори, Архітектурні бюро","Львівська",phone,
                             source_url="https://lun.ua/uk/demo")
                set_work_selected(con,phone,True)
                save_work_result(con,phone,"Зацікавило","КП")
                write_setting(con,"test_encrypted_setting","opaque")
            self.assertEqual(prepare_baseline(path),1)
            backup=path.parent/"backups"/"contacts-before-0.7.6.sqlite3"
            self.assertTrue(backup.is_file())
            with sqlite3.connect(backup) as con:
                self.assertEqual(con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0],1)
                self.assertEqual(con.execute("SELECT value FROM app_settings WHERE key='test_encrypted_setting'").fetchone()[0],"opaque")
            with connect_db(path) as con:
                old=read_contacts(con)[0]
                self.assertFalse(save_contact(con,"Інша назва","Будівельні компанії","Київська",phone,
                                   source_url="https://www.decor.ua/ua/f/demo/",append_only=True))
                self.assertTrue(save_contact(con,"Новий","Будівельні компанії","Київська","+380501234567",
                                             append_only=True))
                self.assertEqual(read_contacts(con,cohort="old"),[old])
                self.assertEqual(len(read_contacts(con,cohort="new")),1)
                self.assertEqual(len(read_contacts(con,categories={"Архітектурні бюро"})),1)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM contact_sources WHERE phone=?",(phone,)).fetchone()[0],2)
            self.assertEqual(prepare_baseline(path),1)
