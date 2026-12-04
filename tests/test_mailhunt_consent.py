import sqlite3
import unittest
from pbradar.mailhunt import init_schema,eligible,suppress
from pbradar.mailhunt_workflow import init_workflow
from pbradar.mailhunt_consent import confirm_newsletter

class QuickConsent(unittest.TestCase):
    def test_new_contact_and_optout(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con)
            init_workflow(con)
            with self.assertRaises(ValueError):
                confirm_newsletter(con,"info@example.com","Company","","phone","")
            self.assertFalse(eligible(con,"info@example.com",marketing=True))
            confirm_newsletter(con,"info@example.com","Company","","phone","Confirmed by company representative")
            confirm_newsletter(con,"info@example.com","Company","","phone","Confirmed by company representative")
            self.assertTrue(eligible(con,"info@example.com",marketing=True))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_work_email").fetchone()[0],1)
            suppress(con,"info@example.com","Unsubscribed")
            with self.assertRaises(ValueError):
                confirm_newsletter(con,"info@example.com","Company","","phone","New note")
            self.assertFalse(eligible(con,"info@example.com",marketing=True))
            confirm_newsletter(con,"test@example.org","","","own","Own mailbox, explicit permission for test and news")
            self.assertTrue(eligible(con,"test@example.org",marketing=True))
