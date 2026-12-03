import io
import sqlite3
import unittest
from unittest.mock import Mock, patch

from pbradar.mailhunt import init_schema, record_permission, eligible, suppress
from pbradar.mailhunt_import import csv_rows, import_rows, bitrix_rows
from pbradar.mailhunt_campaigns import init_campaigns, save_campaign, campaign_status
from pbradar.mailhunt_secrets import seal_key, unseal_key


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        init_schema(self.con)
        init_campaigns(self.con)

    def tearDown(self):
        self.con.close()

    def test_csv_import_never_grants_permission(self):
        rows = csv_rows(io.StringIO("email;company\na@example.com;A\nA@example.com;A\nbad;B\n"))
        self.assertEqual(import_rows(self.con, rows), {"imported": 1, "existing": 1, "invalid": 1})
        self.assertFalse(eligible(self.con, "a@example.com", marketing=True))
        record_permission(self.con, "a@example.com", "marketing_opt_in", "confirmed")
        import_rows(self.con, [{"email": "a@example.com", "company": "A"}])
        self.assertTrue(eligible(self.con, "a@example.com", marketing=True))

    def test_campaign_rechecks_suppression_and_does_not_expand(self):
        import_rows(self.con, [{"email": "a@example.com"}, {"email": "b@example.com"}])
        with self.assertRaises(ValueError):
            save_campaign(self.con, "Campaign", "Title", "Body")
        record_permission(self.con, "a@example.com", "marketing_opt_in", "confirmed")
        cid, count = save_campaign(self.con, "Campaign", "Title", "Body")
        self.assertEqual(count, 1)
        record_permission(self.con, "b@example.com", "marketing_opt_in", "later")
        suppress(self.con, "a@example.com", "unsubscribe")
        self.assertEqual(campaign_status(self.con, cid), {"total": 1, "eligible": 0, "excluded": 1})

    def test_bitrix_scope_and_read_only(self):
        api = Mock()
        api.rows.side_effect = [[{"ID": 1, "ASSIGNED_BY_ID": 8, "TITLE": "A", "EMAIL": [{"VALUE": "a@example.com"}]},
                                 {"ID": 2, "ASSIGNED_BY_ID": 9, "EMAIL": [{"VALUE": "b@example.com"}]}], []]
        rows = list(bitrix_rows(api, 8))
        self.assertEqual([r["email"] for r in rows], ["a@example.com"])
        self.assertEqual([c.args[0] for c in api.rows.call_args_list], ["crm.company.list", "crm.contact.list"])
        api.call.assert_not_called()

    def test_secret_namespace_roundtrip(self):
        with patch("pbradar.mailhunt_secrets._dpapi", side_effect=lambda data, decrypt=False: data[::-1]):
            encrypted = seal_key("secret-test")
            self.assertNotIn("secret-test", encrypted)
            self.assertEqual(unseal_key(encrypted), "secret-test")
            with self.assertRaises(ValueError):
                unseal_key("invalid!")
        with patch("pbradar.mailhunt_secrets._dpapi", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(RuntimeError):
                seal_key("secret-test")
