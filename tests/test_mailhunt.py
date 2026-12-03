import sqlite3
import unittest

from pbradar.mailhunt import (init_schema, save_address, normalize_email, record_permission,
                              eligible, suppress, save_draft)


class MailHuntTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        init_schema(self.con)
        self.email = save_address(self.con, "office@example.com", "Example", "https://example.com")

    def tearDown(self):
        self.con.close()

    def test_default_deny(self):
        self.assertFalse(eligible(self.con, self.email))
        with self.assertRaises(ValueError):
            save_draft(self.con, self.email, "Subject", "Body")

    def test_requested_reply_not_marketing(self):
        record_permission(self.con, self.email, "requested_reply", "Customer requested materials")
        self.assertTrue(eligible(self.con, self.email))
        self.assertFalse(eligible(self.con, self.email, marketing=True))
        self.assertGreater(save_draft(self.con, self.email, "Subject", "Body"), 0)

    def test_suppression_overrides_permission(self):
        record_permission(self.con, self.email, "marketing_opt_in", "Consent record 1")
        self.assertTrue(eligible(self.con, self.email, marketing=True))
        suppress(self.con, self.email, "Unsubscribed")
        save_address(self.con, "OFFICE@EXAMPLE.COM")
        self.assertFalse(eligible(self.con, self.email, marketing=True))
        self.assertFalse(eligible(self.con, self.email))

    def test_invalid_and_missing_evidence(self):
        for value in ("bad", "x@a", "x..y@example.com", "x@-example.com", "x@example.com\nBcc:foo"):
            with self.assertRaises(ValueError):
                normalize_email(value)
        with self.assertRaises(ValueError):
            record_permission(self.con, self.email, "marketing_opt_in", "")

    def test_contact_update_preserves_permission(self):
        record_permission(self.con, self.email, "marketing_opt_in", "CRM evidence")
        save_address(self.con, "OFFICE@EXAMPLE.COM", "Updated")
        self.assertTrue(eligible(self.con, self.email, marketing=True))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM mh_addresses").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
