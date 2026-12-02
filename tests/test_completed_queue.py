import tempfile
import unittest
from pathlib import Path

from pbradar.core import (connect_db, read_contacts, read_work_contacts,
                          save_contact, save_work_result, set_work_completed,
                          set_work_selected)


class CompletedQueueTests(unittest.TestCase):
    def test_archive_and_restore_preserve_fields_and_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "queue.sqlite3"
            phone = "+380671234567"
            with connect_db(path) as con:
                save_contact(con, "ТОВ Будова", "Забудовники", "Львівська", phone)
                set_work_selected(con, phone, True)
                save_work_result(con, phone, "Зацікавило", "Запросили КП",
                                 next_contact_date="2027-02-08", crm_invalid=False,
                                 crm_details={"crm_first_name": "Олена"})
                con.execute("UPDATE work_items SET crm_synced=?,crm_lead_id=? WHERE phone=?",
                            ("saved-hash", 123, phone))
                original = read_work_contacts(con)[0]
                set_work_completed(con, phone, True)
                self.assertEqual(read_work_contacts(con), [])
                self.assertEqual(len(read_work_contacts(con, completed=None)), 1)
            with connect_db(path) as con:
                archived = read_work_contacts(con, completed=True)[0]
                self.assertTrue(archived["completed_at"])
                self.assertTrue(archived["in_work"])
                for key in ("contact_result", "status", "next_contact_date", "crm_first_name",
                            "crm_synced", "crm_lead_id", "crm_ready"):
                    self.assertEqual(archived[key], original[key])
                set_work_completed(con, phone, False)
                self.assertEqual(read_work_contacts(con, completed=True), [])
                self.assertEqual(read_work_contacts(con)[0]["crm_lead_id"], 123)

    def test_return_to_main_clears_archive_state(self):
        with tempfile.TemporaryDirectory() as temp:
            with connect_db(Path(temp) / "queue.sqlite3") as con:
                phone = "+380671234567"
                save_contact(con, "ТОВ Будова", "Забудовники", "Львівська", phone)
                set_work_selected(con, phone, True)
                set_work_completed(con, phone, True)
                set_work_selected(con, phone, False)
                row = read_contacts(con)[0]
                self.assertFalse(row["in_work"])
                self.assertFalse(row["completed_at"])
                self.assertEqual(read_work_contacts(con, completed=None), [])
                with self.assertRaises(ValueError):
                    set_work_completed(con, phone, True)
                set_work_selected(con, phone, True)
                self.assertEqual(len(read_work_contacts(con)), 1)
