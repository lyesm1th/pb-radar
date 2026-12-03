import sqlite3
import unittest
from unittest.mock import Mock

from pbradar.mailhunt import init_schema, save_address, record_permission, eligible
from pbradar.mailhunt_campaigns import init_campaigns, save_campaign, save_details
from pbradar.mailhunt_queue import init_queue, prepare_queue, merge_suppression
from pbradar.mailhunt_brevo import BrevoClient, BrevoError


class QueueTests(unittest.TestCase):
    def test_dry_run_and_suppression(self):
        with sqlite3.connect(":memory:") as con:
            init_schema(con)
            init_campaigns(con)
            init_queue(con)
            email = save_address(con,"a@example.com")
            record_permission(con,email,"marketing_opt_in","record")
            cid,_ = save_campaign(con,"Plan","Subject","Body")
            self.assertEqual(prepare_queue(con,cid),{"prepared":1,"excluded":0})
            old = con.execute("SELECT fingerprint,updated_at FROM mh_queue").fetchone()
            prepare_queue(con,cid)
            self.assertEqual(con.execute("SELECT fingerprint,updated_at FROM mh_queue").fetchone(),old)
            save_details(con,cid,"Plan","New subject","Body")
            prepare_queue(con,cid)
            self.assertNotEqual(con.execute("SELECT fingerprint FROM mh_queue").fetchone()[0],old[0])
            snapshot = {"a@example.com":"Brevo block","unrelated@example.com":"Brevo block"}
            self.assertEqual(merge_suppression(con,snapshot),1)
            self.assertEqual(merge_suppression(con,{}),0)
            self.assertFalse(eligible(con,email,marketing=True))
            self.assertEqual(prepare_queue(con,cid),{"prepared":0,"excluded":1})
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_queue").fetchone()[0],1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM mh_suppression").fetchone()[0],1)

    def test_provider_pagination_and_filter(self):
        api = BrevoClient("test-key",Mock())
        api._get = Mock(side_effect=[
            {"contacts":[{"email":"a@example.com","emailBlacklisted":True}],"count":2},
            {"contacts":[{"email":"b@example.com","emailBlacklisted":False}],"count":2},
            {"contacts":[{"email":"c@example.com"}],"count":1}])
        self.assertEqual(set(api.suppression_snapshot()),{"a@example.com","c@example.com"})
        self.assertEqual(api._get.call_args_list[1].args[1]["offset"],1)

    def test_incomplete_provider_page_fails(self):
        api = BrevoClient("test-key",Mock())
        api._get = Mock(return_value={"contacts":[],"count":1})
        with self.assertRaises(BrevoError):
            api.suppression_snapshot()
